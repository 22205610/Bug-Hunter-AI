"""ARQ worker entrypoint: ``arq bughunter_worker.main.WorkerSettings``."""

import logging
from datetime import UTC, datetime
from typing import Any, ClassVar

from arq import cron, func
from arq.connections import RedisSettings

from bughunter_db import create_engine, session_factory
from bughunter_db.runs import JOB_FUNCTION
from bughunter_worker import logs
from bughunter_worker.config import WorkerConfig
from bughunter_worker.recovery import recover_orphans
from bughunter_worker.runner import execute_run
from bughunter_worker.tasks import browser_check, ping

log = logging.getLogger(__name__)

_config = WorkerConfig()
RECOVERY_SECONDS = {0, 15, 30, 45}


async def startup(ctx: dict[str, Any], config: WorkerConfig | None = None) -> None:
    config = config or _config
    logs.setup(config.log_level, config.log_format)
    config.screenshot_dir.mkdir(parents=True, exist_ok=True)
    ctx["config"] = config
    ctx["engine"] = create_engine(config.database_url)
    ctx["sessions"] = session_factory(ctx["engine"])
    await recover(ctx)
    log.info("worker ready (max %d runs at once)", config.max_jobs)


async def shutdown(ctx: dict[str, Any]) -> None:
    engine = ctx.get("engine")
    if engine is not None:
        await engine.dispose()


async def recover(ctx: dict[str, Any]) -> int:
    """Startup and cron job: end runs orphaned by a stopped worker."""
    config: WorkerConfig = ctx["config"]
    recovered = await recover_orphans(
        ctx["sessions"],
        ctx["redis"],
        now=datetime.now(UTC),
        heartbeat_ttl_s=config.heartbeat_ttl_s,
        queued_lost_after_s=config.queued_lost_after_s,
    )
    return len(recovered)


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        ping,
        browser_check,
        # max_tries=1: a run is never retried; a lost one is marked failed by recovery.
        func(execute_run, name=JOB_FUNCTION, max_tries=1, timeout=_config.job_timeout_s),
    ]
    # Every 15 s: with the 30 s heartbeat TTL an orphan is failed within 45 s (NFR-6: 60 s).
    cron_jobs: ClassVar[list[Any]] = [cron(recover, second=RECOVERY_SECONDS, run_at_startup=False)]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(_config.redis_url)
    max_jobs = _config.max_jobs
    job_timeout = _config.job_timeout_s
    health_check_interval = 10
