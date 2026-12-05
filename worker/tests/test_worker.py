import pytest

from bughunter_worker.config import WorkerConfig
from bughunter_worker.main import WorkerSettings
from bughunter_worker.tasks import browser_check, ping


async def test_ping_returns_pong() -> None:
    assert await ping({}) == "pong"


def test_worker_registers_ping() -> None:
    assert ping in WorkerSettings.functions


def test_worker_settings_have_limits() -> None:
    assert WorkerSettings.max_jobs >= 1
    assert WorkerSettings.job_timeout > 0


def test_config_reads_redis_url_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS_URL", "redis://example:6380/2")

    config = WorkerConfig(_env_file=None)

    assert config.redis_url == "redis://example:6380/2"


def test_redis_settings_parsed_from_dsn() -> None:
    settings = WorkerSettings.redis_settings
    assert settings.host
    assert isinstance(settings.port, int)


def test_worker_registers_browser_check() -> None:
    assert browser_check in WorkerSettings.functions


async def test_browser_check_launches_chromium() -> None:
    version = await browser_check({})

    assert version.split(".")[0].isdigit()
