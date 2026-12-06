"""Projects, testing consent and stored site credentials (FR-3 to FR-6).

Rules:
- A project is only ever reached through its owner (another user's is "not found").
- Consent belongs to a site: changing the base URL clears it (FR-6).
- Credentials belong to a site too: when the site (scheme, host, port) changes they are
  deleted, so a test login is never typed into a different site.
- Passwords are encrypted at rest and never returned; usernames are shown (FR-5).
- Deleting a project deletes everything it produced (NFR-20): its rows go by ON DELETE
  CASCADE, its screenshot files are removed, and a run still executing is told to stop.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from redis.asyncio import Redis
from sqlalchemy import func

from bughunter_api.repositories.projects import ProjectRepository, ProjectRow
from bughunter_api.screenshots import ScreenshotStore
from bughunter_db import Project
from bughunter_db.crypto import CredentialCipher
from bughunter_db.enums import RunStatus
from bughunter_db.runs import CANCEL_TTL_S, cancel_key

__all__ = ["ProjectNotFoundError", "ProjectService", "ProjectView", "site_of"]


class ProjectNotFoundError(Exception):
    """No such project for this user (it may exist for someone else: we do not say)."""


@dataclass(frozen=True)
class ProjectView:
    """What the API shows about a project."""

    id: uuid.UUID
    name: str
    base_url: str
    description: str | None
    has_consent: bool
    consent_confirmed_at: datetime | None
    has_credentials: bool
    credentials_username: str | None
    created_at: datetime
    updated_at: datetime


def site_of(url: str) -> tuple[str, str, int | None]:
    """The origin a URL belongs to: scheme, lower-case host, explicit or default port."""
    parts = urlsplit(url)
    default = {"http": 80, "https": 443}.get(parts.scheme.lower())
    return parts.scheme.lower(), (parts.hostname or "").lower(), parts.port or default


class ProjectService:
    def __init__(
        self,
        repo: ProjectRepository,
        cipher: CredentialCipher,
        *,
        redis: Redis,
        screenshots: ScreenshotStore,
    ) -> None:
        self.repo = repo
        self.cipher = cipher
        self.redis = redis
        self.screenshots = screenshots

    def _view(self, row: ProjectRow) -> ProjectView:
        p, creds = row.project, row.credentials
        return ProjectView(
            id=p.id,
            name=p.name,
            base_url=p.base_url,
            description=p.description,
            has_consent=p.consent_confirmed_at is not None,
            consent_confirmed_at=p.consent_confirmed_at,
            has_credentials=creds is not None,
            credentials_username=self.cipher.decrypt(creds.username_enc) if creds else None,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )

    async def _row(self, project_id: uuid.UUID) -> ProjectRow:
        row = await self.repo.get(project_id)
        if row is None:
            raise ProjectNotFoundError(project_id)
        return row

    async def _reload(self, project: Project) -> ProjectView:
        await self.repo.refresh(project)  # server-side timestamps
        return self._view(await self._row(project.id))

    async def page(self, limit: int, offset: int) -> tuple[list[ProjectView], int]:
        rows, total = await self.repo.page(limit, offset)
        return [self._view(r) for r in rows], total

    async def get(self, project_id: uuid.UUID) -> ProjectView:
        return self._view(await self._row(project_id))

    async def create(self, name: str, base_url: str, description: str | None) -> ProjectView:
        project = await self.repo.add(name, base_url, description)
        await self.repo.commit()
        return await self._reload(project)

    async def update(
        self,
        project_id: uuid.UUID,
        *,
        name: str | None = None,
        base_url: str | None = None,
        description: str | None = None,
        clear_description: bool = False,
    ) -> ProjectView:
        row = await self._row(project_id)
        project = row.project
        if name is not None:
            project.name = name
        if description is not None or clear_description:
            project.description = description
        if base_url is not None and base_url != project.base_url:
            if site_of(base_url) != site_of(project.base_url) and row.credentials is not None:
                await self.repo.delete_credentials(project)
            project.base_url = base_url
            project.consent_confirmed_at = None  # consent applied to the old URL
            project.consent_confirmed_by = None
        await self.repo.commit()
        return await self._reload(project)

    async def delete(self, project_id: uuid.UUID) -> None:
        row = await self._row(project_id)
        runs = await self.repo.runs_of(row.project)
        await self.repo.delete(row.project)
        await self.repo.commit()
        for run_id, status in runs:
            if status is RunStatus.RUNNING:
                # Stop the worker; its writes now fail and it cleans up after itself.
                await self.redis.set(cancel_key(run_id), "1", ex=CANCEL_TTL_S)
            self.screenshots.delete_run(run_id)

    async def confirm_consent(self, project_id: uuid.UUID, user_id: uuid.UUID) -> ProjectView:
        """Record who confirmed permission to test the site, and when (FR-6)."""
        project = (await self._row(project_id)).project
        project.consent_confirmed_at = func.now()  # the database clock, like created_at
        project.consent_confirmed_by = user_id
        await self.repo.commit()
        return await self._reload(project)

    async def set_credentials(self, project_id: uuid.UUID, username: str, password: str) -> None:
        project = (await self._row(project_id)).project
        await self.repo.save_credentials(
            project, self.cipher.encrypt(username), self.cipher.encrypt(password)
        )
        await self.repo.commit()

    async def delete_credentials(self, project_id: uuid.UUID) -> None:
        project = (await self._row(project_id)).project
        await self.repo.delete_credentials(project)
        await self.repo.commit()
