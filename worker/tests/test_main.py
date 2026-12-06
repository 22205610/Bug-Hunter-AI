"""The ARQ worker as deployed: jobs enqueued in Redis, run by a real ``arq`` Worker."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from arq.connections import ArqRedis, RedisSettings
from arq.worker import Worker
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from bughunter_db import TestRun
from bughunter_db.enums import RunStatus
from bughunter_db.runs import JOB_FUNCTION, job_id
from bughunter_worker import main
from bughunter_worker.config import WorkerConfig
from bughunter_worker.main import WorkerSettings
from bughunter_worker.runner import execute_run
from tests.conftest import REDIS_URL, LiveServer, new_run, random_llms

Sessions = async_sessionmaker[AsyncSession]


async def status(sessions: Sessions, run_id: uuid.UUID) -> RunStatus:
    async with sessions() as session:
        run = await session.get(TestRun, run_id)
        assert run is not None
        return run.status


def test_the_run_job_is_registered_without_retries() -> None:
    jobs = {f.name: f for f in WorkerSettings.functions if hasattr(f, "name")}
    job = jobs[JOB_FUNCTION]

    assert job.coroutine is execute_run
    assert job.max_tries == 1
    assert job.timeout_s == WorkerConfig().job_timeout_s > 900  # longer than the longest run
    assert WorkerSettings.cron_jobs
    assert sorted(main.RECOVERY_SECONDS) == [0, 15, 30, 45]  # NFR-6 with the 30 s heartbeat TTL
    assert WorkerSettings.on_startup is main.startup


async def test_an_enqueued_run_is_executed_and_orphans_are_recovered_at_startup(
    shop: LiveServer, sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    orphan = await new_run(
        sessions,
        shop.url,
        status=RunStatus.RUNNING,
        started_at=datetime.now(UTC) - timedelta(minutes=5),
    )
    run_id = await new_run(sessions, shop.url, max_steps=2)
    arq = ArqRedis.from_url(REDIS_URL)
    job = await arq.enqueue_job(JOB_FUNCTION, str(run_id), _job_id=job_id(run_id))
    assert job is not None
    # The same run enqueued twice is one job (the API retrying cannot start it twice).
    assert await arq.enqueue_job(JOB_FUNCTION, str(run_id), _job_id=job_id(run_id)) is None

    async def startup(ctx: dict[str, Any]) -> None:
        await main.startup(ctx, config)

    worker = Worker(
        functions=WorkerSettings.functions,
        redis_settings=RedisSettings.from_dsn(REDIS_URL),
        on_startup=startup,
        on_shutdown=main.shutdown,
        ctx={"llm_factory": random_llms()},
        burst=True,
        handle_signals=False,
        poll_delay=0.1,
    )
    try:
        await worker.main()
    finally:
        await worker.close()
        await arq.aclose()

    assert await job.result(timeout=5) == "completed"
    assert await status(sessions, run_id) is RunStatus.COMPLETED
    assert await status(sessions, orphan) is RunStatus.FAILED
    assert config.screenshot_dir.is_dir()


async def test_the_cron_job_recovers_orphans(
    sessions: Sessions, redis: Redis, config: WorkerConfig
) -> None:
    orphan = await new_run(
        sessions,
        "http://shop.test",
        status=RunStatus.RUNNING,
        started_at=datetime.now(UTC) - timedelta(minutes=5),
    )

    count = await main.recover({"config": config, "sessions": sessions, "redis": redis})

    assert count == 1
    assert await status(sessions, orphan) is RunStatus.FAILED


async def test_shutdown_without_startup_is_harmless() -> None:
    await main.shutdown({})
