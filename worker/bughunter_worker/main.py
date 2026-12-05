"""ARQ worker entrypoint: ``arq bughunter_worker.main.WorkerSettings``."""

from typing import Any, ClassVar

from arq.connections import RedisSettings

from bughunter_worker.config import WorkerConfig
from bughunter_worker.tasks import browser_check, ping

_config = WorkerConfig()


class WorkerSettings:
    functions: ClassVar[list[Any]] = [ping, browser_check]
    redis_settings = RedisSettings.from_dsn(_config.redis_url)
    max_jobs = _config.max_jobs
    job_timeout = _config.job_timeout_seconds
    health_check_interval = 10
