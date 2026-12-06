"""Orphaned runs (T-6, NFR-6: marked failed within 60 s of a worker dying).

A run left ``running`` by a worker that crashed has no heartbeat any more; a run left
``queued`` whose ARQ job vanished (Redis lost its data) would wait forever. Both are
ended as ``failed`` with their partial results kept. Every worker runs this at start-up and
then every 15 s; the conditional UPDATE in ``finish`` makes concurrent recoveries safe.
"""

import logging
import uuid
from datetime import datetime, timedelta

from arq.jobs import Job, JobStatus
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bughunter_db import TestRun
from bughunter_db.enums import RunStatus
from bughunter_db.runs import finish, heartbeat_key, job_id, publish_all

log = logging.getLogger(__name__)

WORKER_LOST = "the worker running this run stopped unexpectedly"
JOB_LOST = "the run's job was lost before a worker started it"


async def job_exists(redis: Redis, run_id: uuid.UUID) -> bool:
    status = await Job(job_id(run_id), redis).status()
    return status is not JobStatus.not_found


async def recover_orphans(
    sessions: async_sessionmaker[AsyncSession],
    redis: Redis,
    *,
    now: datetime,
    heartbeat_ttl_s: int,
    queued_lost_after_s: int,
) -> list[uuid.UUID]:
    """End orphaned runs as failed; returns their ids."""
    recovered: list[uuid.UUID] = []
    async with sessions() as session:
        running = (
            await session.execute(
                select(TestRun.id).where(
                    TestRun.status == RunStatus.RUNNING,
                    # A run that has just been claimed already has its heartbeat; the margin
                    # only guards against clock skew between workers.
                    TestRun.started_at < now - timedelta(seconds=heartbeat_ttl_s),
                )
            )
        ).scalars()
        queued = (
            await session.execute(
                select(TestRun.id).where(
                    TestRun.status == RunStatus.QUEUED,
                    TestRun.created_at < now - timedelta(seconds=queued_lost_after_s),
                )
            )
        ).scalars()
        candidates = [(run_id, RunStatus.RUNNING) for run_id in running] + [
            (run_id, RunStatus.QUEUED) for run_id in queued
        ]
    for run_id, status in candidates:
        if status is RunStatus.RUNNING:
            if await redis.exists(heartbeat_key(run_id)):
                continue
            message = WORKER_LOST
        else:
            if await job_exists(redis, run_id):
                continue  # still waiting for a free worker slot
            message = JOB_LOST
        async with sessions() as session:
            payloads = await finish(
                session,
                run_id,
                expected=status,
                status=RunStatus.FAILED,
                message=message,
                now=now,
            )
            await session.commit()
        if payloads:
            log.warning("run %s marked failed: %s", run_id, message)
            await publish_all(redis, payloads)
            recovered.append(run_id)
    return recovered
