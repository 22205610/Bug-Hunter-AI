"""The run helpers shared by the API and the worker: keys, events and finishing a run."""

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_db import Project, RunEvent, TestRun, User
from bughunter_db.enums import RunStatus
from bughunter_db.runs import (
    cancel_key,
    channel,
    event,
    finish,
    heartbeat_key,
    job_id,
    last_seq,
    publish_all,
    store_event,
)

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
SCHEMA = Path(__file__).parents[2] / "docs/architecture/schemas/run-event.schema.json"


class Recorder:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[tuple[str, dict[str, Any]]] = []

    async def publish(self, channel: Any, message: Any, **kwargs: Any) -> int:
        if self.fail:
            raise ConnectionError("redis is down")
        self.sent.append((channel, json.loads(message)))
        return 1


async def new_run(session: AsyncSession, status: RunStatus = RunStatus.RUNNING) -> TestRun:
    user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x")
    session.add(user)
    await session.flush()
    project = Project(owner_id=user.id, name="Shop", base_url="http://localhost:8080")
    session.add(project)
    await session.flush()
    run = TestRun(project_id=project.id, status=status, config={}, steps_count=3, bugs_count=1)
    session.add(run)
    await session.commit()
    return run


def test_names_are_derived_from_the_run_id() -> None:
    run_id = uuid.UUID("12345678-1234-5678-1234-567812345678")
    assert job_id(run_id) == f"run:{run_id}"
    assert cancel_key(run_id) == f"bh:run:{run_id}:cancel"
    assert heartbeat_key(run_id) == f"bh:run:{run_id}:heartbeat"
    assert channel(run_id) == f"run:{run_id}"


def test_event_has_the_schema_shape_with_a_utc_timestamp() -> None:
    run_id = uuid.uuid4()
    local = NOW.astimezone(timezone(timedelta(hours=5)))

    payload = event(run_id, 3, "run.status", {"status": "running"}, local)

    assert payload == {
        "run_id": str(run_id),
        "seq": 3,
        "ts": "2026-12-06T12:00:00Z",
        "type": "run.status",
        "data": {"status": "running"},
    }
    assert set(payload) == set(json.loads(SCHEMA.read_text())["required"])


async def test_last_seq_is_zero_without_events_then_the_highest(session: AsyncSession) -> None:
    run = await new_run(session)
    assert await last_seq(session, run.id) == 0

    for seq in (1, 2, 3):
        store_event(session, event(run.id, seq, "run.status", {"status": "running"}, NOW))
    await session.commit()

    assert await last_seq(session, run.id) == 3
    stored = (await session.scalars(select(RunEvent).order_by(RunEvent.seq))).all()
    assert [e.payload["seq"] for e in stored] == [1, 2, 3]
    assert stored[0].type == "run.status"


async def test_finish_ends_the_run_and_adds_the_two_closing_events(session: AsyncSession) -> None:
    run = await new_run(session)
    store_event(session, event(run.id, 1, "run.status", {"status": "running"}, NOW))
    await session.commit()

    payloads = await finish(
        session,
        run.id,
        expected=RunStatus.RUNNING,
        status=RunStatus.FAILED,
        message="no LLM available",
        now=NOW,
        values={"llm_fallbacks": 2},
    )
    await session.commit()

    assert [(p["seq"], p["type"]) for p in payloads] == [(2, "run.status"), (3, "run.finished")]
    assert payloads[0]["data"] == {"status": "failed", "message": "no LLM available"}
    assert payloads[1]["data"] == {
        "status": "failed",
        "steps": 3,
        "bugs": 1,
        "error": "no LLM available",
    }
    await session.refresh(run)
    assert (run.status, run.error, run.finished_at, run.llm_fallbacks) == (
        RunStatus.FAILED,
        "no LLM available",
        NOW,
        2,
    )
    assert await last_seq(session, run.id) == 3


async def test_finish_keeps_the_message_out_of_error_unless_failed(session: AsyncSession) -> None:
    run = await new_run(session)

    payloads = await finish(
        session,
        run.id,
        expected=RunStatus.RUNNING,
        status=RunStatus.COMPLETED,
        message="reached the limit of 3 steps",
        now=NOW,
    )
    await session.commit()

    assert payloads[0]["data"]["message"] == "reached the limit of 3 steps"
    assert "error" not in payloads[1]["data"]
    await session.refresh(run)
    assert run.error is None


async def test_finish_without_a_message(session: AsyncSession) -> None:
    run = await new_run(session, RunStatus.QUEUED)

    payloads = await finish(
        session,
        run.id,
        expected=RunStatus.QUEUED,
        status=RunStatus.CANCELLED,
        message=None,
        now=NOW,
    )

    assert payloads[0]["data"] == {"status": "cancelled"}


async def test_finish_does_nothing_when_the_run_is_no_longer_expected(
    session: AsyncSession,
) -> None:
    """Exactly one of two racing parties ends a run."""
    run = await new_run(session)
    first = await finish(
        session, run.id, expected=RunStatus.RUNNING, status=RunStatus.FAILED, message="a", now=NOW
    )
    await session.commit()

    second = await finish(
        session,
        run.id,
        expected=RunStatus.RUNNING,
        status=RunStatus.CANCELLED,
        message="b",
        now=NOW,
    )
    await session.commit()

    assert len(first) == 2
    assert second == []
    await session.refresh(run)
    assert run.status is RunStatus.FAILED
    assert await last_seq(session, run.id) == 2


async def test_finish_refuses_a_status_that_is_not_final(session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="not a final status"):
        await finish(
            session,
            uuid.uuid4(),
            expected=RunStatus.QUEUED,
            status=RunStatus.RUNNING,
            message=None,
            now=NOW,
        )


async def test_publish_all_sends_in_order_on_the_run_channel() -> None:
    run_id = uuid.uuid4()
    payloads = [event(run_id, n, "run.status", {"status": "running"}, NOW) for n in (1, 2)]
    recorder = Recorder()

    await publish_all(recorder, payloads)

    assert recorder.sent == [(channel(run_id), payloads[0]), (channel(run_id), payloads[1])]


async def test_publish_all_logs_instead_of_raising(caplog: pytest.LogCaptureFixture) -> None:
    """Live updates are best effort: the stored log is what clients replay from."""
    payload = event(uuid.uuid4(), 7, "run.finished", {"status": "completed"}, NOW)

    with caplog.at_level(logging.WARNING):
        await publish_all(Recorder(fail=True), [payload])

    assert "could not publish run.finished event 7" in caplog.text
