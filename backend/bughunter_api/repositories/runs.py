"""Test runs, reached only through their project's owner (FR-3): another user's run is simply
not found, whatever its id."""

import uuid
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_db import Project, TestRun
from bughunter_db.enums import RunStatus


class RunRepository:
    def __init__(self, session: AsyncSession, owner_id: uuid.UUID) -> None:
        self.session = session
        self.owner_id = owner_id

    def _owned(self) -> Select[TestRun]:
        return (
            select(TestRun)
            .join(Project, Project.id == TestRun.project_id)
            .where(Project.owner_id == self.owner_id)
        )

    async def page(
        self, project_id: uuid.UUID, limit: int, offset: int
    ) -> tuple[list[TestRun], int]:
        """Newest first (ties broken by id, so pages never overlap)."""
        total = await self.session.scalar(
            select(func.count()).select_from(TestRun).where(TestRun.project_id == project_id)
        )
        runs = await self.session.scalars(
            self._owned()
            .where(TestRun.project_id == project_id)
            .order_by(TestRun.created_at.desc(), TestRun.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(runs), int(total or 0)

    async def get(self, run_id: uuid.UUID) -> TestRun | None:
        return await self.session.scalar(self._owned().where(TestRun.id == run_id))

    async def add(self, project: Project, config: dict[str, Any]) -> TestRun:
        if project.owner_id != self.owner_id:
            raise PermissionError("project belongs to another user")
        run = TestRun(project_id=project.id, status=RunStatus.QUEUED, config=config)
        self.session.add(run)
        await self.session.flush()
        return run

    async def commit(self) -> None:
        await self.session.commit()

    async def refresh(self, run: TestRun) -> None:
        await self.session.refresh(run)
