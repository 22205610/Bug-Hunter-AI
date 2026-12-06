"""``execute_run`` end to end: a real browser on the demo shop, a real database and Redis."""

import asyncio
import json
import logging
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from redis.asyncio import Redis
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bughunter_agent.models import BugCategory
from bughunter_agent.providers import ConfigError
from bughunter_db import Bug, Project, RunEvent, Screenshot, Step, TestRun
from bughunter_db.enums import RunStatus
from bughunter_db.runs import cancel_key, channel, finish, heartbeat_key
from bughunter_worker.config import WorkerConfig
from bughunter_worker.logs import RunIdFilter
from bughunter_worker.runner import RedisCancel, agent_config, execute_run, llm_from_env
from tests.conftest import (
    CrashingProvider,
    FakeLLMs,
    HangingProvider,
    LiveServer,
    ctx,
    new_run,
    random_llms,
)

SCHEMA = json.loads(
    (Path(__file__).parents[2] / "docs/architecture/schemas/run-event.schema.json").read_text()
)
VALIDATOR = Draft202012Validator(SCHEMA)

Sessions = async_sessionmaker[AsyncSession]


async def load_run(sessions: Sessions, run_id: uuid.UUID) -> TestRun:
    async with sessions() as session:
        run = await session.get(TestRun, run_id)
        assert run is not None
        return run


async def events(sessions: Sessions, run_id: uuid.UUID) -> list[dict[str, Any]]:
    async with sessions() as session:
        rows = await session.scalars(
            select(RunEvent).where(RunEvent.run_id == run_id).order_by(RunEvent.seq)
        )
        return [row.payload for row in rows]


def check_log(log: list[dict[str, Any]]) -> None:
    """Every event matches the schema; seq runs 1, 2, 3 ... without gaps; one final pair."""
    for payload in log:
        VALIDATOR.validate(payload)
    assert [e["seq"] for e in log] == list(range(1, len(log) + 1))
    assert [e["type"] for e in log[-2:]] == ["run.status", "run.finished"]
    assert sum(e["type"] == "run.finished" for e in log) == 1


async def wait_for(condition: Any, limit_s: float = 30.0) -> None:
    deadline = time.monotonic() + limit_s
    while not await condition():
        assert time.monotonic() < deadline, "condition not reached in time"
        await asyncio.sleep(0.05)


async def steps_recorded(sessions: Sessions, run_id: uuid.UUID) -> int:
    return (await load_run(sessions, run_id)).steps_count


# --- a whole run ------------------------------------------------------------------------


async def test_a_run_records_steps_bugs_screenshots_and_events(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    run_id = await new_run(sessions, shop.url, max_steps=4, llm_provider="ollama")
    llms = random_llms()
    pubsub = redis.pubsub()
    await pubsub.subscribe(channel(run_id))

    result = await execute_run(ctx(config, sessions, redis, llms), str(run_id))

    assert result == "completed"
    assert llms.requested == ["ollama"]  # the run's chosen provider comes first
    assert llms.closed == 1
    run = await load_run(sessions, run_id)
    assert run.status is RunStatus.COMPLETED
    assert run.started_at is not None
    assert run.finished_at is not None
    assert run.error is None
    assert run.steps_count == 4
    assert run.llm_calls >= 3  # step 1 opens the start page without asking the LLM

    async with sessions() as session:
        steps = (await session.scalars(select(Step).where(Step.run_id == run_id))).all()
        shots = (await session.scalars(select(Screenshot).where(Screenshot.run_id == run_id))).all()
        bugs = (await session.scalars(select(Bug).where(Bug.run_id == run_id))).all()
    assert sorted(s.idx for s in steps) == [1, 2, 3, 4]
    first = min(steps, key=lambda s: s.idx)
    assert first.action["type"] == "navigate"
    assert len(shots) == 4
    for shot in shots:
        file = config.screenshot_dir / shot.path
        assert shot.path.startswith(f"{run_id}/")
        assert shot.path.endswith(".jpg")
        assert file.is_file()
        assert file.stat().st_size == shot.size_bytes
        assert shot.width > 0
        assert shot.height > 0
    assert {s.screenshot_id for s in steps} == {s.id for s in shots}
    assert run.bugs_count == len(bugs)
    assert len({b.fingerprint for b in bugs}) == len(bugs)

    log = await events(sessions, run_id)
    check_log(log)
    assert log[0]["data"] == {"status": "running"}
    assert [e["data"]["index"] for e in log if e["type"] == "step.completed"] == [1, 2, 3, 4]
    assert {e["data"]["bug_id"] for e in log if e["type"] == "bug.found"} == {
        str(b.id) for b in bugs
    }
    assert log[-1]["data"] == {"status": "completed", "steps": 4, "bugs": len(bugs)}

    # The same events went out live, in order, after being stored.
    published: list[dict[str, Any]] = []
    deadline = time.monotonic() + 5
    while len(published) < len(log) and time.monotonic() < deadline:
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
        if message is not None:  # None: nothing yet, or the subscribe confirmation
            published.append(json.loads(message["data"]))
    await pubsub.aclose()  # type: ignore[no-untyped-call]
    assert published == log

    assert not await redis.exists(heartbeat_key(run_id), cancel_key(run_id))


async def test_two_runs_at_once_keep_their_data_apart(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    """NFR-4: a worker runs two runs concurrently."""
    first = await new_run(sessions, shop.url, max_steps=3)
    second = await new_run(sessions, shop.url, max_steps=3)

    results = await asyncio.gather(
        execute_run(ctx(config, sessions, redis, random_llms(1)), str(first)),
        execute_run(ctx(config, sessions, redis, random_llms(2)), str(second)),
    )

    assert list(results) == ["completed", "completed"]
    for run_id in (first, second):
        log = await events(sessions, run_id)
        check_log(log)
        assert {e["run_id"] for e in log} == {str(run_id)}
        assert (await load_run(sessions, run_id)).steps_count == 3


# --- runs that do not start -------------------------------------------------------------


async def test_a_run_that_is_no_longer_queued_is_skipped(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    """Cancelled while queued, or a job delivered twice: never executed."""
    run_id = await new_run(sessions, shop.url, status=RunStatus.CANCELLED)

    assert await execute_run(ctx(config, sessions, redis), str(run_id)) == "skipped"

    assert (await load_run(sessions, run_id)).status is RunStatus.CANCELLED
    assert await events(sessions, run_id) == []
    assert not await redis.exists(heartbeat_key(run_id))


async def test_without_a_usable_llm_the_run_fails_with_the_reason(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    run_id = await new_run(sessions, shop.url)

    def no_llm(name: str) -> Any:
        raise ConfigError("no usable LLM provider: gemini skipped: GEMINI_API_KEY is not set")

    result = await execute_run(ctx(config, sessions, redis, no_llm), str(run_id))

    assert result == "failed"
    run = await load_run(sessions, run_id)
    assert run.error == (
        "LLM configuration: no usable LLM provider: gemini skipped: GEMINI_API_KEY is not set"
    )
    log = await events(sessions, run_id)
    check_log(log)
    assert log[-1]["data"]["error"] == run.error


# --- stopping a run ---------------------------------------------------------------------


async def test_cancel_before_the_first_step_is_honoured_by_the_agent(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    run_id = await new_run(sessions, shop.url)
    await redis.set(cancel_key(run_id), "1")

    assert await execute_run(ctx(config, sessions, redis), str(run_id)) == "cancelled"

    run = await load_run(sessions, run_id)
    assert (run.status, run.steps_count, run.error) == (RunStatus.CANCELLED, 0, None)
    log = await events(sessions, run_id)
    check_log(log)
    assert log[-2]["data"] == {"status": "cancelled", "message": "cancelled by the user"}
    assert not await redis.exists(cancel_key(run_id))


async def test_cancel_stops_a_busy_step_within_ten_seconds(
    shop: LiveServer, sessions: Sessions, redis: Redis, tmp_path: Path, database_url: str
) -> None:
    """FR-9 with the production timings: the LLM never answers, so the agent cannot reach a
    step boundary; the worker interrupts it after the grace period. Step 1 is kept."""
    config = WorkerConfig(
        _env_file=None, database_url=database_url, screenshot_dir=tmp_path, log_format="text"
    )
    assert (config.cancel_poll_s, config.cancel_grace_s) == (1.0, 5.0)
    run_id = await new_run(sessions, shop.url)
    hanging = HangingProvider()
    job = asyncio.create_task(
        execute_run(ctx(config, sessions, redis, FakeLLMs(hanging)), str(run_id))
    )
    await wait_for(lambda: steps_recorded(sessions, run_id))
    await wait_for(lambda: asyncio.sleep(0, hanging.calls > 0))

    asked = time.monotonic()
    await redis.set(cancel_key(run_id), "1")
    result = await job
    elapsed = time.monotonic() - asked

    assert result == "cancelled"
    assert elapsed < 10, f"took {elapsed:.1f} s"
    run = await load_run(sessions, run_id)
    assert (run.status, run.steps_count) == (RunStatus.CANCELLED, 1)
    check_log(await events(sessions, run_id))


async def test_a_step_that_overruns_the_time_limit_is_stopped(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    run_id = await new_run(sessions, shop.url, max_duration_s=2)

    result = await execute_run(
        ctx(config, sessions, redis, FakeLLMs(HangingProvider())), str(run_id)
    )

    assert result == "timed_out"
    run = await load_run(sessions, run_id)
    assert run.status is RunStatus.TIMED_OUT
    assert run.steps_count == 1
    log = await events(sessions, run_id)
    check_log(log)
    assert log[-2]["data"]["message"] == "reached the time limit of 2 s"


async def test_a_crash_fails_the_run_and_keeps_its_partial_results(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    run_id = await new_run(sessions, shop.url)
    llms = FakeLLMs(CrashingProvider(), fallbacks=1)

    assert await execute_run(ctx(config, sessions, redis, llms), str(run_id)) == "failed"

    run = await load_run(sessions, run_id)
    assert (run.status, run.error, run.steps_count) == (
        RunStatus.FAILED,
        "internal error: RuntimeError",
        1,
    )
    assert llms.closed == 1
    check_log(await events(sessions, run_id))


async def test_a_worker_shutdown_fails_the_run_and_propagates(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    """ARQ cancels running jobs when it stops; the run must not stay 'running'."""
    run_id = await new_run(sessions, shop.url)
    hanging = HangingProvider()
    job = asyncio.create_task(
        execute_run(ctx(config, sessions, redis, FakeLLMs(hanging)), str(run_id))
    )
    await wait_for(lambda: asyncio.sleep(0, hanging.calls > 0))

    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job

    run = await load_run(sessions, run_id)
    assert (run.status, run.error) == (RunStatus.FAILED, "the worker stopped during the run")
    check_log(await events(sessions, run_id))
    assert not await redis.exists(heartbeat_key(run_id))


async def test_the_heartbeat_is_kept_alive_while_running(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    run_id = await new_run(sessions, shop.url)
    hanging = HangingProvider()
    job = asyncio.create_task(
        execute_run(ctx(config, sessions, redis, FakeLLMs(hanging)), str(run_id))
    )
    await wait_for(lambda: asyncio.sleep(0, hanging.calls > 0))
    await redis.delete(heartbeat_key(run_id))  # as if it had expired

    await wait_for(lambda: redis.exists(heartbeat_key(run_id)), limit_s=5)
    ttl = await redis.ttl(heartbeat_key(run_id))
    await redis.set(cancel_key(run_id), "1")
    config.cancel_grace_s = 0
    assert await job == "cancelled"
    assert 0 < ttl <= config.heartbeat_ttl_s


# --- logs -------------------------------------------------------------------------------


class ListHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


async def test_every_log_line_of_a_run_carries_its_id(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    """T-6 / NFR-14: the worker's and the agent's lines, so one run's logs can be filtered."""
    run_id = await new_run(sessions, shop.url, max_steps=2)
    handler = ListHandler()
    handler.addFilter(RunIdFilter())
    records = handler.records
    root = logging.getLogger()
    root.addHandler(handler)
    level = root.level
    root.setLevel(logging.INFO)
    try:
        await execute_run(ctx(config, sessions, redis), str(run_id))
    finally:
        root.removeHandler(handler)
        root.setLevel(level)

    lines = [r for r in records if r.name.startswith("bughunter")]
    assert any(r.getMessage().startswith("run started") for r in lines)
    assert any(r.getMessage().startswith("run completed") for r in lines)
    assert {getattr(r, "run_id", None) for r in lines} == {str(run_id)}


# --- pieces -----------------------------------------------------------------------------


def test_agent_config_maps_the_stored_run_config() -> None:
    config = agent_config(
        "http://shop.test",
        {
            "max_steps": 12,
            "max_duration_s": 90,
            "detectors": ["console", "visual"],
            "focus": "cart",
        },
    )

    assert (config.base_url, config.max_steps, config.max_duration_s) == (
        "http://shop.test",
        12,
        90,
    )
    assert config.detectors == (BugCategory.CONSOLE, BugCategory.VISUAL)
    assert config.focus == "cart"


def test_agent_config_defaults_match_the_api() -> None:
    config = agent_config("http://shop.test", {})

    assert (config.max_steps, config.max_duration_s, config.focus) == (30, 300, None)
    assert set(config.detectors) == set(BugCategory)


def build_llm(env: dict[str, str], provider: str) -> Any:
    return llm_from_env(env)(provider)


def test_llm_from_env_puts_the_chosen_provider_first() -> None:
    env = {"LLM_PROVIDER": "gemini", "LLM_FALLBACK_PROVIDERS": "gemini", "GEMINI_API_KEY": "x"}

    llm = build_llm(env, "ollama")  # nothing is sent until the first request

    assert llm.provider.name.startswith("ollama:")
    assert " -> gemini:" in llm.provider.name
    assert llm.fallbacks() == 0


async def test_llm_from_env_without_a_usable_provider_raises() -> None:
    build = llm_from_env({"LLM_FALLBACK_PROVIDERS": "none"})

    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        build("gemini")


class BrokenRedis:
    async def exists(self, *keys: str) -> int:
        raise ConnectionError("redis is down")


async def test_the_cancel_token_survives_a_redis_error(caplog: pytest.LogCaptureFixture) -> None:
    token = RedisCancel(BrokenRedis(), uuid.uuid4())  # type: ignore[arg-type]

    assert await token.is_cancelled() is False
    assert "could not read the cancel flag" in caplog.text


async def test_a_run_already_ended_elsewhere_is_not_ended_twice(
    shop: LiveServer,
    sessions: Sessions,
    redis: Redis,
    config: WorkerConfig,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """E.g. recovery failed it during a Redis outage: its record stands, no second final pair."""
    run_id = await new_run(sessions, shop.url)
    hanging = HangingProvider()
    job = asyncio.create_task(
        execute_run(ctx(config, sessions, redis, FakeLLMs(hanging)), str(run_id))
    )
    await wait_for(lambda: asyncio.sleep(0, hanging.calls > 0))
    async with sessions() as session:
        await finish(
            session,
            run_id,
            expected=RunStatus.RUNNING,
            status=RunStatus.FAILED,
            message="recovered",
            now=datetime.now(UTC),
        )
        await session.commit()

    config.cancel_grace_s = 0
    await redis.set(cancel_key(run_id), "1")
    assert await job == "cancelled"

    assert (await load_run(sessions, run_id)).error == "recovered"
    check_log(await events(sessions, run_id))
    assert "already finished elsewhere" in caplog.text


def test_llm_notes_are_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        build_llm({"LLM_FALLBACK_PROVIDERS": "gemini"}, "ollama")

    assert "gemini skipped: GEMINI_API_KEY is not set" in caplog.text


async def test_deleting_the_project_mid_run_leaves_no_files(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    """What the API does on project delete: rows go, the cancel flag is set."""
    run_id = await new_run(sessions, shop.url)
    hanging = HangingProvider()
    job = asyncio.create_task(
        execute_run(ctx(config, sessions, redis, FakeLLMs(hanging)), str(run_id))
    )
    await wait_for(lambda: asyncio.sleep(0, hanging.calls > 0))
    assert any((config.screenshot_dir / str(run_id)).iterdir())  # step 1 was saved
    async with sessions() as session:
        run = await session.get(TestRun, run_id)
        assert run is not None
        await session.execute(delete(Project).where(Project.id == run.project_id))
        await session.commit()

    config.cancel_grace_s = 0
    await redis.set(cancel_key(run_id), "1")
    assert await job == "cancelled"  # what the job tried to record; nothing is left to record

    assert not (config.screenshot_dir / str(run_id)).exists()
