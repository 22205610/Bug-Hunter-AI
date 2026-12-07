"""The database sink on its own, with hand-made records (cases a short real run may not hit)."""

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bughunter_agent.models import (
    BugCategory,
    BugRecord,
    ClickAction,
    RunStatus,
    Severity,
    StepOutcome,
    StepRecord,
)
from bughunter_db import Bug, RunEvent, Step, TestRun
from bughunter_db.enums import RunStatus as DbStatus
from bughunter_worker.sink import DbEventSink
from tests.conftest import new_run

Sessions = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 6, 12, tzinfo=UTC)


class Recorder:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def publish(self, channel: Any, message: Any, **kwargs: Any) -> int:
        self.sent.append(message)
        return 1


def bug(occurrences: int, first_step: int = 1) -> BugRecord:
    return BugRecord(
        fingerprint="a" * 40,
        category=BugCategory.CONSOLE,
        severity=Severity.HIGH,
        title="TypeError on the cart page",
        description="",
        url="http://shop.test/cart",
        detector="console",
        confidence=1.0,
        evidence={"when": NOW},  # not JSON by itself: stored as a string
        reproduction_steps=["Open /cart"],
        first_step=first_step,
        occurrences=occurrences,
    )


async def sink_for(sessions: Sessions, tmp_path: Path) -> tuple[DbEventSink, uuid.UUID]:
    run_id = await new_run(sessions, "http://shop.test", status=DbStatus.RUNNING)
    return DbEventSink(run_id, sessions, Recorder(), tmp_path, clock=lambda: NOW), run_id


async def test_a_step_without_screenshot_or_action(sessions: Sessions, tmp_path: Path) -> None:
    sink, run_id = await sink_for(sessions, tmp_path)

    await sink.step_completed(
        StepRecord(
            index=1,
            url_before="about:blank",
            url_after="http://shop.test/",
            action=None,
            outcome=StepOutcome.FAILED,
            error="navigation timed out",
            duration_ms=-1,
        )
    )

    async with sessions() as session:
        step = await session.scalar(select(Step).where(Step.run_id == run_id))
        payload = await session.scalar(select(RunEvent.payload).where(RunEvent.run_id == run_id))
    assert step is not None
    assert (step.action, step.screenshot_id, step.error) == ({}, None, "navigation timed out")
    assert payload is not None
    assert payload["data"] == {
        "index": 1,
        "url": "http://shop.test/",
        "action": {"type": "none"},
        "outcome": "failed",
        "duration_ms": 0,
    }
    assert not any(tmp_path.iterdir())  # noqa: ASYNC240 - a test assertion


async def test_a_step_event_names_its_target(sessions: Sessions, tmp_path: Path) -> None:
    sink, run_id = await sink_for(sessions, tmp_path)

    await sink.step_completed(
        StepRecord(
            index=1,
            url_before="http://shop.test/",
            url_after="http://shop.test/cart",
            action=ClickAction(element_id="e-0a1b2c", reasoning="add"),
            target_label="Add to cart " + "x" * 300,
            outcome=StepOutcome.SUCCESS,
            duration_ms=5,
        )
    )

    async with sessions() as session:
        payload = await session.scalar(select(RunEvent.payload).where(RunEvent.run_id == run_id))
    assert payload is not None
    assert payload["data"]["target"] == ("Add to cart " + "x" * 300)[:200]


async def test_a_bug_seen_again_updates_its_occurrences(sessions: Sessions, tmp_path: Path) -> None:
    sink, run_id = await sink_for(sessions, tmp_path)

    await sink.bug_found(bug(1), is_new=True)
    await sink.bug_found(bug(3), is_new=False)

    async with sessions() as session:
        bugs = (await session.scalars(select(Bug).where(Bug.run_id == run_id))).all()
        run = await session.get(TestRun, run_id)
        log = (
            await session.scalars(
                select(RunEvent.payload).where(RunEvent.run_id == run_id).order_by(RunEvent.seq)
            )
        ).all()
    assert len(bugs) == 1
    assert bugs[0].occurrences == 3
    assert bugs[0].evidence == {"when": str(NOW)}
    assert bugs[0].description is None
    assert bugs[0].first_step_id is None  # step 1 was not recorded by this sink
    assert run is not None
    assert run.bugs_count == 1
    assert [e["data"]["occurrences"] for e in log] == [1, 3]
    assert {e["data"]["bug_id"] for e in log} == {str(bugs[0].id)}
    assert len(sink.publisher.sent) == 2  # type: ignore[attr-defined]


async def test_only_the_running_status_is_reported_by_the_sink(
    sessions: Sessions, tmp_path: Path
) -> None:
    """The job records the final status itself, with statistics (runner._finish)."""
    sink, run_id = await sink_for(sessions, tmp_path)

    await sink.run_status(RunStatus.RUNNING)
    await sink.run_status(RunStatus.COMPLETED, "done")

    async with sessions() as session:
        log = (
            await session.scalars(select(RunEvent.payload).where(RunEvent.run_id == run_id))
        ).all()
    assert [e["data"] for e in log] == [{"status": "running"}]


async def test_a_step_that_cannot_be_stored_leaves_no_file(
    sessions: Sessions, tmp_path: Path
) -> None:
    """The run was deleted with its project while the agent was in a step."""
    sink, run_id = await sink_for(sessions, tmp_path)
    async with sessions() as session:
        await session.execute(delete(TestRun).where(TestRun.id == run_id))
        await session.commit()

    with pytest.raises(IntegrityError):
        await sink.step_completed(
            StepRecord(
                index=1,
                url_before="about:blank",
                url_after="http://shop.test/",
                action=None,
                outcome=StepOutcome.SUCCESS,
                duration_ms=5,
                screenshot=b"\xff\xd8\xff\xd9",
            )
        )

    assert not (tmp_path / str(run_id) / "0001.jpg").exists()
