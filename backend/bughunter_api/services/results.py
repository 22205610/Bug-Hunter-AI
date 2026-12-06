"""Reading and curating what a run found (FR-14, FR-27 to FR-30, NFR-20).

- Bugs come most severe first; counts per severity cover the whole run, so a filtered view
  can still show every tab's total (FR-28).
- Triage marks a bug confirmed or false positive, with the time (FR-29).
- Comparison matches bugs by fingerprint, which is stable across runs (FR-30).
- A run's screenshots can be deleted once it has finished (NFR-20); steps and bugs stay.
- A finished run's report bundles its bugs (with screenshots) and steps (FR-31).
"""

import asyncio
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func

from bughunter_api.reports import ReportData
from bughunter_api.repositories.results import ResultRepository
from bughunter_api.repositories.runs import RunRepository
from bughunter_api.screenshots import ScreenshotStore
from bughunter_db import Bug, Step, TestRun
from bughunter_db.enums import FINISHED_STATUSES, BugCategory, Severity, TriageStatus

SEVERITY_RANK = {Severity.CRITICAL: 0, Severity.HIGH: 1, Severity.MEDIUM: 2, Severity.LOW: 3}


class NotFoundError(Exception):
    """No such run, bug or screenshot for this user."""


class RunActiveError(Exception):
    """The run has not finished yet."""


class DifferentProjectError(Exception):
    """Runs of two different projects cannot be compared."""


def most_severe_first(bugs: Sequence[Bug]) -> list[Bug]:
    return sorted(bugs, key=lambda b: (SEVERITY_RANK[b.severity], b.created_at, b.id))


@dataclass(frozen=True)
class Comparison:
    base: TestRun
    head: TestRun
    new: list[Bug]
    fixed: list[Bug]
    persisting: list[Bug]


class ResultService:
    def __init__(self, runs: RunRepository, results: ResultRepository, store: ScreenshotStore):
        self.runs = runs
        self.results = results
        self.store = store

    async def run(self, run_id: uuid.UUID) -> TestRun:
        run = await self.runs.get(run_id)
        if run is None:
            raise NotFoundError(run_id)
        return run

    async def steps(self, run_id: uuid.UUID, limit: int, offset: int) -> tuple[list[Step], int]:
        await self.run(run_id)
        return await self.results.steps(run_id, limit, offset)

    async def events(self, run_id: uuid.UUID, after_seq: int) -> list[dict[str, Any]]:
        await self.run(run_id)
        return await self.results.events(run_id, after_seq)

    async def bugs(
        self,
        run_id: uuid.UUID,
        *,
        severities: Sequence[Severity] = (),
        categories: Sequence[BugCategory] = (),
        triage: TriageStatus | None = None,
    ) -> tuple[list[Bug], dict[Severity, int]]:
        await self.run(run_id)
        bugs = await self.results.bugs(
            run_id, severities=severities, categories=categories, triage=triage
        )
        counts = await self.results.severity_counts(run_id)
        return most_severe_first(bugs), {s: counts.get(s, 0) for s in Severity}

    async def bug(self, bug_id: uuid.UUID) -> Bug:
        bug = await self.results.bug(bug_id)
        if bug is None:
            raise NotFoundError(bug_id)
        return bug

    async def triage(self, bug_id: uuid.UUID, status: TriageStatus) -> Bug:
        bug = await self.bug(bug_id)
        bug.triage = status
        bug.triaged_at = None if status is TriageStatus.UNTRIAGED else func.now()
        await self.results.commit()
        await self.results.session.refresh(bug)
        return bug

    async def compare(self, head_id: uuid.UUID, base_id: uuid.UUID) -> Comparison:
        head, base = await self.run(head_id), await self.run(base_id)
        if head.project_id != base.project_id:
            raise DifferentProjectError(base_id)
        head_bugs = most_severe_first(await self.results.bugs(head_id))
        base_bugs = most_severe_first(await self.results.bugs(base_id))
        before = {b.fingerprint for b in base_bugs}
        after = {b.fingerprint for b in head_bugs}
        return Comparison(
            base=base,
            head=head,
            new=[b for b in head_bugs if b.fingerprint not in before],
            fixed=[b for b in base_bugs if b.fingerprint not in after],
            persisting=[b for b in head_bugs if b.fingerprint in before],
        )

    async def screenshot_file(self, screenshot_id: uuid.UUID) -> Path:
        shot = await self.results.screenshot(screenshot_id)
        file = self.store.file(shot.path) if shot is not None else None
        if file is None:
            raise NotFoundError(screenshot_id)
        return file

    async def report(self, run_id: uuid.UUID) -> ReportData:
        """Everything the report shows; only for a finished run (FR-31)."""
        run = await self.run(run_id)
        if run.status not in FINISHED_STATUSES:
            raise RunActiveError(run_id)
        bugs = most_severe_first(await self.results.bugs(run_id))
        shots = await self.results.screenshots_of(
            [b.screenshot_id for b in bugs if b.screenshot_id]
        )
        images = {}
        for shot_id, shot in shots.items():
            file = self.store.file(shot.path)
            if file is not None:
                images[shot_id] = await asyncio.to_thread(file.read_bytes)
        return ReportData(
            project=await self.results.project_of(run),
            run=run,
            bugs=bugs,
            steps=await self.results.all_steps(run_id),
            images=images,
            generated_at=datetime.now(UTC),
        )

    async def delete_screenshots(self, run_id: uuid.UUID) -> None:
        run = await self.run(run_id)
        if run.status not in FINISHED_STATUSES:
            raise RunActiveError(run_id)  # the worker may still be writing them
        await self.results.delete_screenshots(run_id)
        await self.results.commit()  # rows first: a file left behind is unreachable
        self.store.delete_run(run_id)
