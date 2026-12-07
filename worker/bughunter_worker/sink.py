"""The agent's EventSink, backed by PostgreSQL and Redis (ADR 0006, ADR 0007).

Every step and bug is committed as it happens, so a run that is cancelled, times out or
crashes keeps everything recorded until then (FR-9, NFR-5). Each event is stored with the
next ``seq`` and published after the commit. The worker is the only writer for a running run,
so an in-memory counter gives gap-free ``seq`` values.
"""

import asyncio
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bughunter_agent.models import BugRecord, RunStatus, StepRecord
from bughunter_db import Bug, Screenshot, Step, TestRun
from bughunter_db.enums import BugCategory, Severity, StepOutcome
from bughunter_db.runs import EventType, Publisher, event, publish_all, store_event
from bughunter_worker import screenshots


class DbEventSink:
    def __init__(
        self,
        run_id: uuid.UUID,
        sessions: async_sessionmaker[AsyncSession],
        publisher: Publisher,
        screenshot_dir: Path,
        *,
        first_seq: int = 1,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.run_id = run_id
        self.sessions = sessions
        self.publisher = publisher
        self.screenshot_dir = screenshot_dir
        self.next_seq = first_seq
        self.clock = clock
        self.lock = asyncio.Lock()
        self.steps = 0
        self.bugs = 0
        self.step_ids: dict[int, uuid.UUID] = {}
        self.step_screenshots: dict[int, uuid.UUID] = {}
        self.bug_ids: dict[str, uuid.UUID] = {}

    # --- events ---

    def _event(
        self, session: AsyncSession, type_: EventType, data: dict[str, Any]
    ) -> dict[str, Any]:
        payload = event(self.run_id, self.next_seq, type_, data, self.clock())
        self.next_seq += 1
        store_event(session, payload)
        return payload

    async def _publish(self, payloads: list[dict[str, Any]]) -> None:
        await publish_all(self.publisher, payloads)

    async def emit(self, type_: EventType, data: dict[str, Any]) -> None:
        """Store and publish one event on its own."""
        async with self.lock, self.sessions() as session:
            payload = self._event(session, type_, data)
            await session.commit()
        await self._publish([payload])

    # --- EventSink protocol ---

    async def run_status(self, status: RunStatus, message: str | None = None) -> None:
        """The agent reports ``running`` when it starts; the job records the final status
        itself, with statistics, once the loop returns (see runner.finish)."""
        if status is RunStatus.RUNNING:
            await self.emit("run.status", {"status": "running"})

    async def step_completed(self, step: StepRecord) -> None:
        async with self.lock:
            stored: screenshots.StoredScreenshot | None = None
            try:
                async with self.sessions() as session:
                    shot_id = None
                    if step.screenshot:
                        stored = await asyncio.to_thread(
                            screenshots.save,
                            self.screenshot_dir,
                            self.run_id,
                            step.index,
                            step.screenshot,
                        )
                        shot = Screenshot(
                            run_id=self.run_id,
                            path=stored.path,
                            width=stored.width,
                            height=stored.height,
                            size_bytes=stored.size_bytes,
                            sha256=stored.sha256,
                        )
                        session.add(shot)
                        await session.flush()
                        shot_id = shot.id
                    row = Step(
                        run_id=self.run_id,
                        idx=step.index,
                        url=step.url_before,
                        action=step.action.model_dump(mode="json") if step.action else {},
                        outcome=StepOutcome(step.outcome.value),
                        error=step.error,
                        duration_ms=step.duration_ms,
                        screenshot_id=shot_id,
                    )
                    session.add(row)
                    await session.flush()
                    await session.execute(
                        update(TestRun)
                        .where(TestRun.id == self.run_id)
                        .values(
                            steps_count=TestRun.steps_count + 1,
                            llm_calls=TestRun.llm_calls + step.llm_calls,
                            invalid_llm_outputs=TestRun.invalid_llm_outputs
                            + step.invalid_llm_outputs,
                        )
                    )
                    data: dict[str, Any] = {
                        "index": step.index,
                        "url": step.url_after,
                        "action": row.action or {"type": "none"},
                        "outcome": step.outcome.value,
                        "duration_ms": max(0, step.duration_ms),
                    }
                    if shot_id is not None:
                        data["screenshot_id"] = str(shot_id)
                    if step.target_label:
                        data["target"] = step.target_label[:200]  # shown in words in the UI
                    payload = self._event(session, "step.completed", data)
                    await session.commit()
            except BaseException:
                # Not recorded (e.g. the project was deleted meanwhile): no file without a row.
                if stored is not None:
                    (self.screenshot_dir / stored.path).unlink(missing_ok=True)
                raise
            self.steps += 1
            self.step_ids[step.index] = row.id
            if shot_id is not None:
                self.step_screenshots[step.index] = shot_id
        await self._publish([payload])

    async def bug_found(self, bug: BugRecord, is_new: bool) -> None:
        async with self.lock:
            async with self.sessions() as session:
                bug_id = self.bug_ids.get(bug.fingerprint)
                if bug_id is None:
                    row = Bug(
                        run_id=self.run_id,
                        fingerprint=bug.fingerprint,
                        category=BugCategory(bug.category.value),
                        severity=Severity(bug.severity.value),
                        title=bug.title,
                        description=bug.description or None,
                        url=bug.url,
                        detector=bug.detector,
                        confidence=bug.confidence,
                        occurrences=bug.occurrences,
                        evidence=json.loads(json.dumps(bug.evidence, default=str)),
                        repro_steps=bug.reproduction_steps,
                        first_step_id=self.step_ids.get(bug.first_step),
                        screenshot_id=self.step_screenshots.get(bug.first_step),
                    )
                    session.add(row)
                    await session.flush()
                    bug_id = row.id
                    await session.execute(
                        update(TestRun)
                        .where(TestRun.id == self.run_id)
                        .values(bugs_count=TestRun.bugs_count + 1)
                    )
                    self.bugs += 1
                else:
                    await session.execute(
                        update(Bug).where(Bug.id == bug_id).values(occurrences=bug.occurrences)
                    )
                payload = self._event(
                    session,
                    "bug.found",
                    {
                        "bug_id": str(bug_id),
                        "title": bug.title,
                        "category": bug.category.value,
                        "severity": bug.severity.value,
                        "occurrences": bug.occurrences,
                    },
                )
                await session.commit()
            self.bug_ids[bug.fingerprint] = bug_id
        await self._publish([payload])
