"""Projects and their stored credentials, always scoped to one owner (FR-3).

The repository is created for a user and every query filters by that user's id, so a
forgotten check elsewhere cannot reach another user's projects: they simply are not found.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_db import Project, ProjectCredentials, TestRun
from bughunter_db.enums import RunStatus


@dataclass(frozen=True)
class ProjectRow:
    project: Project
    credentials: ProjectCredentials | None


class ProjectRepository:
    def __init__(self, session: AsyncSession, owner_id: uuid.UUID) -> None:
        self.session = session
        self.owner_id = owner_id

    def _select(self) -> Any:
        return (
            select(Project, ProjectCredentials)
            .outerjoin(ProjectCredentials, ProjectCredentials.project_id == Project.id)
            .where(Project.owner_id == self.owner_id)
        )

    async def page(self, limit: int, offset: int) -> tuple[list[ProjectRow], int]:
        """Newest first (ties broken by id, so pages never overlap)."""
        total = await self.session.scalar(
            select(func.count()).select_from(Project).where(Project.owner_id == self.owner_id)
        )
        result = await self.session.execute(
            self._select()
            .order_by(Project.created_at.desc(), Project.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return [ProjectRow(p, c) for p, c in result.all()], int(total or 0)

    async def get(self, project_id: uuid.UUID) -> ProjectRow | None:
        row = (await self.session.execute(self._select().where(Project.id == project_id))).first()
        return ProjectRow(row[0], row[1]) if row else None

    async def add(self, name: str, base_url: str, description: str | None) -> Project:
        project = Project(
            owner_id=self.owner_id, name=name, base_url=base_url, description=description
        )
        self.session.add(project)
        await self.session.flush()
        return project

    async def runs_of(self, project: Project) -> list[tuple[uuid.UUID, RunStatus]]:
        result = await self.session.execute(
            select(TestRun.id, TestRun.status).where(TestRun.project_id == self._owned(project))
        )
        return [(run_id, status) for run_id, status in result.all()]

    async def delete(self, project: Project) -> None:
        """Runs, steps, bugs, screenshots rows and events go with it (ON DELETE CASCADE)."""
        await self.session.delete(project)
        await self.session.flush()

    def _owned(self, project: Project) -> uuid.UUID:
        """Credential writes take a project loaded through this repository, never a bare id."""
        if project.owner_id != self.owner_id:
            raise PermissionError("project belongs to another user")
        return project.id

    async def save_credentials(
        self, project: Project, username_enc: bytes, password_enc: bytes
    ) -> None:
        values = {"username_enc": username_enc, "password_enc": password_enc}
        statement = (
            insert(ProjectCredentials)
            .values(project_id=self._owned(project), **values)
            .on_conflict_do_update(
                index_elements=[ProjectCredentials.project_id],
                set_={**values, "updated_at": func.now()},
            )
        )
        await self.session.execute(statement)

    async def delete_credentials(self, project: Project) -> None:
        await self.session.execute(
            delete(ProjectCredentials).where(ProjectCredentials.project_id == self._owned(project))
        )

    async def commit(self) -> None:
        await self.session.commit()

    async def refresh(self, project: Project) -> None:
        await self.session.refresh(project)
