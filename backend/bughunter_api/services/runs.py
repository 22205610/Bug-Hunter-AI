"""Starting, listing and cancelling test runs (US-6, US-7, FR-6 to FR-10, ADR 0007).

- A run starts only on a project whose owner confirmed permission to test the site (FR-6).
- Starting returns at once with the queued run (FR-8); the worker executes it.
- Cancelling a queued run ends it here; a running one is flagged in Redis and the worker
  stops it within 10 s (FR-9). Either way, partial results are kept.
"""

import logging
import uuid
from datetime import datetime
from typing import Any, cast

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_api.queue import RunQueue
from bughunter_api.repositories.projects import ProjectRepository
from bughunter_api.repositories.runs import RunRepository
from bughunter_db import TestRun
from bughunter_db.enums import FINISHED_STATUSES, RunStatus
from bughunter_db.runs import CANCEL_TTL_S, cancel_key, finish, publish_all

log = logging.getLogger(__name__)

CANCELLED_BY_USER = "cancelled by the user"
QUEUE_DOWN = "the job queue was unavailable, so the run could not be started"


class ProjectNotFoundError(Exception):
    pass


class RunNotFoundError(Exception):
    pass


class ConsentRequiredError(Exception):
    """FR-6: no confirmed permission to test the project's site."""


class RunFinishedError(Exception):
    pass


class QueueUnavailableError(Exception):
    pass


class RunService:
    def __init__(
        self,
        session: AsyncSession,
        owner_id: uuid.UUID,
        *,
        queue: RunQueue,
        redis: Redis,
    ) -> None:
        self.session = session
        self.runs = RunRepository(session, owner_id)
        self.projects = ProjectRepository(session, owner_id)
        self.queue = queue
        self.redis = redis

    async def page(
        self, project_id: uuid.UUID, limit: int, offset: int
    ) -> tuple[list[TestRun], int]:
        if await self.projects.get(project_id) is None:
            raise ProjectNotFoundError(project_id)
        return await self.runs.page(project_id, limit, offset)

    async def get(self, run_id: uuid.UUID) -> TestRun:
        run = await self.runs.get(run_id)
        if run is None:
            raise RunNotFoundError(run_id)
        return run

    async def start(self, project_id: uuid.UUID, config: dict[str, Any]) -> TestRun:
        row = await self.projects.get(project_id)
        if row is None:
            raise ProjectNotFoundError(project_id)
        if row.project.consent_confirmed_at is None:
            raise ConsentRequiredError(project_id)
        run = await self.runs.add(row.project, config)
        await self.runs.commit()  # stored before it is queued: the worker must find it
        try:
            await self.queue.enqueue(run.id)
        except Exception as exc:
            log.error("could not enqueue run %s: %s", run.id, exc)
            await self._end_queued(run, RunStatus.FAILED, QUEUE_DOWN)
            raise QueueUnavailableError(run.id) from exc
        await self.runs.refresh(run)
        return run

    async def cancel(self, run_id: uuid.UUID) -> TestRun:
        run = await self.get(run_id)
        if run.status in FINISHED_STATUSES:
            raise RunFinishedError(run_id)
        if run.status is RunStatus.QUEUED and await self._end_queued(
            run, RunStatus.CANCELLED, CANCELLED_BY_USER
        ):
            return run  # it never started; the worker will skip its job
        # Running (or claimed by a worker a moment ago): ask the worker to stop it.
        await self.redis.set(cancel_key(run.id), "1", ex=CANCEL_TTL_S)
        await self.runs.refresh(run)
        return run

    async def _end_queued(self, run: TestRun, status: RunStatus, message: str) -> bool:
        payloads = await finish(
            self.session,
            run.id,
            expected=RunStatus.QUEUED,
            status=status,
            message=message,
            now=cast(datetime, await self.session.scalar(select(func.now()))),  # created_at's clock
        )
        await self.runs.commit()
        await publish_all(self.redis, payloads)
        await self.runs.refresh(run)
        return bool(payloads)
