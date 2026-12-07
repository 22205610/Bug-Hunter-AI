"""Fault injection through the whole job (NFR-5, NFR-6): a real browser, database and Redis,
with one thing broken in the middle of a run.

Each run must still reach exactly one final state, keep the steps recorded before the fault,
and leave a gap-free event log. The agent's own fault tests (agent/tests/test_loop.py) cover
the same faults inside the loop; these prove that the job records the outcome.

| Fault                          | Expected                                                   |
|--------------------------------|------------------------------------------------------------|
| every LLM reply is invalid JSON | completed with fallback actions; invalid outputs counted   |
| the LLM goes down mid-run       | failed "no LLM available"; earlier steps kept              |
| the target site goes down       | failed "browser error: cannot recover the page"; steps kept |
| Redis goes down mid-run         | completed; every event stored, only the live copies lost   |
| PostgreSQL goes down mid-run    | the job stops; orphan recovery fails the run, steps kept   |
"""

import json
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bughunter_agent.llm.base import LLMRequest, LLMResponse, ProviderUnavailableError
from bughunter_agent.llm.fake import ScriptedProvider
from bughunter_db.enums import RunStatus
from bughunter_db.session import create_engine, session_factory
from bughunter_worker.config import WorkerConfig
from bughunter_worker.recovery import recover_orphans
from bughunter_worker.runner import execute_run
from tests.conftest import FakeLLMs, LiveServer, ctx, new_run
from tests.test_runner import check_log, events, load_run

Sessions = async_sessionmaker[AsyncSession]
SCROLL = {"type": "scroll", "direction": "down", "reasoning": "look further down"}
CLOSED_DB = "postgresql+asyncpg://bughunter:unused@127.0.0.1:1/bughunter"


class Steps:
    """An LLM that scrolls, and calls ``on_call(n)`` before its n-th answer (1-based)."""

    name = "faulty"

    def __init__(self, on_call: Any = None, reply: dict[str, Any] | None = None) -> None:
        self.calls = 0
        self.on_call = on_call
        self.reply = reply or SCROLL

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        if self.on_call is not None:
            await self.on_call(self.calls)
        return LLMResponse(json.dumps(self.reply), self.name, 0)


class FlakyRedis:
    """The real client until ``down``; then every command fails as if Redis had stopped."""

    def __init__(self, inner: Redis) -> None:
        self.inner = inner
        self.down = False

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self.inner, name)
        if not self.down or not callable(attr):
            return attr

        async def broken(*_args: Any, **_kwargs: Any) -> Any:
            raise RedisConnectionError("Error 111 connecting to redis. Connection refused.")

        return broken


class FlakySessions:
    """The real session factory until ``down``; then one bound to a closed port."""

    def __init__(self, inner: Sessions) -> None:
        self.inner = inner
        self.engine = create_engine(CLOSED_DB)
        self.broken = session_factory(self.engine)
        self.down = False

    def __call__(self) -> AsyncSession:
        return (self.broken if self.down else self.inner)()


# --- the LLM ------------------------------------------------------------------------------


async def test_invalid_json_every_time_still_completes_with_fallback_actions(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    run_id = await new_run(sessions, shop.url, max_steps=3)
    llm = ScriptedProvider(then="this is not JSON {")

    assert await execute_run(ctx(config, sessions, redis, FakeLLMs(llm)), str(run_id)) == (
        "completed"
    )
    run = await load_run(sessions, run_id)
    assert run.steps_count == 3
    assert run.invalid_llm_outputs >= 2 * 3  # every attempt of steps 2 and 3, repairs included
    check_log(await events(sessions, run_id))


async def test_an_llm_outage_mid_run_fails_the_run_and_keeps_its_steps(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    run_id = await new_run(sessions, shop.url, max_steps=10)
    llm = ScriptedProvider([SCROLL, SCROLL], then=ProviderUnavailableError("503 from provider"))

    assert await execute_run(ctx(config, sessions, redis, FakeLLMs(llm)), str(run_id)) == "failed"
    run = await load_run(sessions, run_id)
    assert run.error is not None
    assert run.error.startswith("no LLM available")
    assert run.steps_count == 3  # the start page and the two answered steps
    check_log(await events(sessions, run_id))


# --- the target site ------------------------------------------------------------------------


async def test_a_target_that_goes_down_mid_run_fails_the_run_and_keeps_its_steps(
    sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    site = LiveServer("none").start()
    pages = iter(["/products", "/deals", "/about", "/contact"])

    async def stop_on_second_call(n: int) -> None:
        if n == 2:
            site.stop()

    class Navigate(Steps):
        async def complete(self, request: LLMRequest) -> LLMResponse:
            self.reply = {"type": "navigate", "url": next(pages), "reasoning": "next page"}
            return await super().complete(request)

    run_id = await new_run(sessions, site.url, max_steps=6)
    llm = Navigate(on_call=stop_on_second_call)
    assert await execute_run(ctx(config, sessions, redis, FakeLLMs(llm)), str(run_id)) == ("failed")
    run = await load_run(sessions, run_id)
    # The page could not be observed, and the start page could not be reloaded either.
    assert run.error is not None
    assert run.error.startswith("browser error: cannot recover the page")
    assert "ERR_CONNECTION_REFUSED" in run.error
    assert run.steps_count == 2  # the start page and /products, recorded before the outage
    check_log(await events(sessions, run_id))


# --- the infrastructure ---------------------------------------------------------------------


async def test_a_redis_outage_mid_run_loses_live_copies_not_results(
    shop: LiveServer,
    sessions: Sessions,
    redis: Redis,
    config: WorkerConfig,
    caplog: pytest.LogCaptureFixture,
) -> None:
    flaky = FlakyRedis(redis)

    async def break_redis(n: int) -> None:
        if n == 2:
            flaky.down = True

    run_id = await new_run(sessions, shop.url, max_steps=4)
    pubsub = redis.pubsub()
    await pubsub.subscribe(f"run:{run_id}")
    caplog.set_level(logging.WARNING)
    context = ctx(config, sessions, redis, FakeLLMs(Steps(on_call=break_redis)))
    context["redis"] = flaky

    assert await execute_run(context, str(run_id)) == "completed"

    log = await events(sessions, run_id)
    check_log(log)  # every event is stored, so a client catches up by replay (ADR 0006)
    published = []
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:  # None also stands for the subscribe confirmation
        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.2)
        if message is not None:
            published.append(json.loads(message["data"]))
    await pubsub.aclose()  # type: ignore[no-untyped-call]
    assert 0 < len(published) < len(log)
    assert [e["seq"] for e in published] == list(range(1, len(published) + 1))
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(w.startswith("heartbeat failed") for w in warnings)
    assert any("publish" in w for w in warnings), warnings


async def test_a_database_outage_mid_run_is_ended_by_orphan_recovery(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    """The job cannot record anything while PostgreSQL is down, so it stops; once the
    database is back, orphan recovery (NFR-6) fails the run and its earlier steps remain."""
    flaky = FlakySessions(sessions)

    async def break_db(n: int) -> None:
        if n == 2:
            flaky.down = True

    run_id = await new_run(sessions, shop.url, max_steps=6)
    context = ctx(config, sessions, redis, FakeLLMs(Steps(on_call=break_db)))
    context["sessions"] = flaky
    try:
        with pytest.raises(OSError, match=r"Connect call failed|Connection refused"):
            await execute_run(context, str(run_id))
    finally:
        await flaky.engine.dispose()

    run = await load_run(sessions, run_id)
    assert run.status is RunStatus.RUNNING  # nothing could record the end
    recovered = await recover_orphans(
        sessions,
        redis,
        now=datetime.now(UTC) + timedelta(seconds=config.heartbeat_ttl_s + 1),
        heartbeat_ttl_s=config.heartbeat_ttl_s,
        queued_lost_after_s=config.queued_lost_after_s,
    )
    assert recovered == [run_id]
    run = await load_run(sessions, run_id)
    assert run.status is RunStatus.FAILED
    assert run.steps_count == 2  # recorded before the outage
    check_log(await events(sessions, run_id))
