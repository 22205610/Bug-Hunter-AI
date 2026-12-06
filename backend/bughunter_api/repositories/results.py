"""What a run produced: steps, events, bugs and screenshots. Every query joins up to the
project's owner (FR-3), so another user's rows are not found, whatever the id."""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Select, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_db import Bug, Project, RunEvent, Screenshot, Step, TestRun
from bughunter_db.enums import BugCategory, Severity, TriageStatus


class ResultRepository:
    def __init__(self, session: AsyncSession, owner_id: uuid.UUID) -> None:
        self.session = session
        self.owner_id = owner_id

    def _owned_runs(self) -> Select[Any]:
        return (
            select(TestRun.id)
            .join(Project, Project.id == TestRun.project_id)
            .where(Project.owner_id == self.owner_id)
        )

    async def steps(self, run_id: uuid.UUID, limit: int, offset: int) -> tuple[list[Step], int]:
        total = await self.session.scalar(
            select(func.count()).select_from(Step).where(Step.run_id == run_id)
        )
        rows = await self.session.scalars(
            select(Step).where(Step.run_id == run_id).order_by(Step.idx).limit(limit).offset(offset)
        )
        return list(rows), int(total or 0)

    async def all_steps(self, run_id: uuid.UUID) -> list[Step]:
        return list(
            await self.session.scalars(select(Step).where(Step.run_id == run_id).order_by(Step.idx))
        )

    async def project_of(self, run: TestRun) -> Project:
        project = await self.session.get(Project, run.project_id)
        if project is None or project.owner_id != self.owner_id:  # pragma: no cover - owned run
            raise PermissionError("project belongs to another user")
        return project

    async def events(self, run_id: uuid.UUID, after_seq: int) -> list[dict[str, Any]]:
        rows = await self.session.scalars(
            select(RunEvent.payload)
            .where(RunEvent.run_id == run_id, RunEvent.seq > after_seq)
            .order_by(RunEvent.seq)
        )
        return list(rows)

    async def bugs(
        self,
        run_id: uuid.UUID,
        *,
        severities: Sequence[Severity] = (),
        categories: Sequence[BugCategory] = (),
        triage: TriageStatus | None = None,
    ) -> list[Bug]:
        query = select(Bug).where(Bug.run_id == run_id)
        if severities:
            query = query.where(Bug.severity.in_(severities))
        if categories:
            query = query.where(Bug.category.in_(categories))
        if triage is not None:
            query = query.where(Bug.triage == triage)
        return list(await self.session.scalars(query))

    async def severity_counts(self, run_id: uuid.UUID) -> dict[Severity, int]:
        rows = await self.session.execute(
            select(Bug.severity, func.count()).where(Bug.run_id == run_id).group_by(Bug.severity)
        )
        return {severity: int(count) for severity, count in rows.all()}

    async def bug(self, bug_id: uuid.UUID) -> Bug | None:
        return await self.session.scalar(
            select(Bug).where(Bug.id == bug_id, Bug.run_id.in_(self._owned_runs()))
        )

    async def screenshot(self, screenshot_id: uuid.UUID) -> Screenshot | None:
        return await self.session.scalar(
            select(Screenshot).where(
                Screenshot.id == screenshot_id, Screenshot.run_id.in_(self._owned_runs())
            )
        )

    async def screenshots_of(self, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, Screenshot]:
        rows = await self.session.scalars(select(Screenshot).where(Screenshot.id.in_(ids)))
        return {row.id: row for row in rows}

    async def delete_screenshots(self, run_id: uuid.UUID) -> None:
        """Rows only; steps and bugs keep their data, their screenshot_id becomes NULL."""
        await self.session.execute(delete(Screenshot).where(Screenshot.run_id == run_id))

    async def commit(self) -> None:
        await self.session.commit()
