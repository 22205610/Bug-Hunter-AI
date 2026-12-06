"""Worker tests run real runs: real PostgreSQL, real Redis, real Chromium against the demo shop,
with network-free LLMs (the random baseline, or scripted ones that hang or crash).

- PostgreSQL: a fresh, migrated database per test session (bughunter_db.testing).
- Redis: ``TEST_REDIS_URL``, default ``redis://localhost:6379/14`` (database 14: the backend
  tests use 15 and a developer's data lives in 0); flushed before each test.

Start both with ``docker compose up -d postgres redis``.
"""

import asyncio
import os
import socket
import threading
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from bughunter_agent.baseline import RandomProvider
from bughunter_agent.llm.base import LLMProvider, LLMRequest, LLMResponse
from bughunter_db import Project, TestRun, User
from bughunter_db.enums import RunStatus
from bughunter_db.session import session_factory
from bughunter_db.testing import migrate, scratch_database, truncate_all
from bughunter_demo.config import Settings
from bughunter_demo.main import create_app
from bughunter_worker.config import WorkerConfig
from bughunter_worker.runner import LLM, LLMFactory

REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/14")


class LiveServer:
    """The demo shop in a uvicorn thread, on a socket bound up front."""

    def __init__(
        self, demo_bugs: str = "all", slow_scale: float = 0.1, password: str | None = None
    ) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        settings = Settings(
            demo_bugs=demo_bugs,
            demo_slow_scale=slow_scale,
            demo_password=SecretStr(password) if password else None,
        )
        app = create_app(settings)
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="critical"))
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        try:
            self.server.run(sockets=[self.sock])
        except BaseException as exc:
            self.error = exc

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "LiveServer":
        self.thread.start()
        deadline = time.monotonic() + 30
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError(f"demo server did not start: {self.error!r}")
            time.sleep(0.02)
        return self

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)
        self.sock.close()


@pytest.fixture(scope="session")
def shop() -> Iterator[LiveServer]:
    server = LiveServer().start()
    yield server
    server.stop()


# --- databases --------------------------------------------------------------------------


@pytest.fixture(scope="session")
async def database_url() -> AsyncIterator[str]:
    async with scratch_database("bughunter_worker_test") as url:
        await migrate(url)
        yield url


@pytest.fixture(scope="session")
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(database_url)
    yield eng
    await eng.dispose()


@pytest.fixture
async def sessions(engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Every table is emptied after each test."""
    yield session_factory(engine)
    await truncate_all(engine)


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    client = Redis.from_url(REDIS_URL, decode_responses=True)
    await client.flushdb()
    yield client
    await client.aclose()


@pytest.fixture
def config(tmp_path: Path, database_url: str) -> WorkerConfig:
    """Production values except where a test would otherwise wait for minutes."""
    return WorkerConfig(
        _env_file=None,
        redis_url=REDIS_URL,
        database_url=database_url,
        screenshot_dir=tmp_path / "screenshots",
        log_format="text",
        heartbeat_interval_s=0.2,
        overrun_grace_s=1.0,
    )


# --- LLMs -------------------------------------------------------------------------------


class HangingProvider:
    """Never answers: the agent is stuck inside a step until something interrupts it."""

    name = "hanging"

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        await asyncio.Event().wait()
        raise AssertionError("unreachable")  # pragma: no cover


class CrashingProvider:
    """A bug in the worker or agent, not an LLM failure."""

    name = "crashing"

    async def complete(self, request: LLMRequest) -> LLMResponse:
        raise RuntimeError("boom")


@dataclass
class FakeLLMs:
    """An LLMFactory for ``ctx["llm_factory"]`` that records what it was asked for."""

    provider: LLMProvider
    fallbacks: int = 0
    requested: list[str] = field(default_factory=list)
    closed: int = 0

    def __call__(self, name: str) -> LLM:
        self.requested.append(name)

        async def close() -> None:
            self.closed += 1

        return LLM(self.provider, close, lambda: self.fallbacks)


def random_llms(seed: int = 7) -> FakeLLMs:
    return FakeLLMs(RandomProvider(seed))


# --- rows -------------------------------------------------------------------------------


async def new_run(
    sessions: async_sessionmaker[AsyncSession],
    base_url: str,
    *,
    status: RunStatus = RunStatus.QUEUED,
    created_at: datetime | None = None,
    started_at: datetime | None = None,
    **run_config: Any,
) -> uuid.UUID:
    async with sessions() as session:
        user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x")
        session.add(user)
        await session.flush()
        project = Project(owner_id=user.id, name="Shop", base_url=base_url)
        session.add(project)
        await session.flush()
        stored = {
            "max_steps": 4,
            "max_duration_s": 120,
            "llm_provider": "gemini",
            "detectors": ["console", "network", "performance", "visual", "validation"],
        }
        stored.update(run_config)
        run = TestRun(project_id=project.id, status=status, config=stored, started_at=started_at)
        if created_at is not None:
            run.created_at = created_at
        session.add(run)
        await session.commit()
        return run.id


def ctx(
    config: WorkerConfig,
    sessions: async_sessionmaker[AsyncSession],
    redis: Redis,
    llms: LLMFactory | None = None,
) -> dict[str, Any]:
    return {
        "config": config,
        "sessions": sessions,
        "redis": redis,
        "llm_factory": llms or random_llms(),
        "clock": lambda: datetime.now(UTC),
    }
