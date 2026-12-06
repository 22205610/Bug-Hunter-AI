"""The job queue the API puts runs on (ARQ on Redis, ADR 0001). The worker executes them."""

import uuid
from typing import Protocol

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from bughunter_db.runs import JOB_FUNCTION, job_id


class RunQueue(Protocol):
    async def enqueue(self, run_id: uuid.UUID) -> None: ...
    async def aclose(self) -> None: ...


class ArqQueue:
    def __init__(self, pool: ArqRedis) -> None:
        self.pool = pool

    @classmethod
    async def connect(cls, redis_url: str) -> "ArqQueue":
        return cls(await create_pool(RedisSettings.from_dsn(redis_url)))

    async def enqueue(self, run_id: uuid.UUID) -> None:
        """One job per run (the job id is the run's): enqueuing twice cannot start it twice."""
        await self.pool.enqueue_job(JOB_FUNCTION, str(run_id), _job_id=job_id(run_id))

    async def aclose(self) -> None:
        await self.pool.aclose()
