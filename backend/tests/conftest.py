"""Backend tests run the real app against real PostgreSQL and Redis.

- PostgreSQL: a fresh, migrated database per test session (bughunter_db.testing explains how
  the server is found); every table is emptied after each test.
- Redis: ``TEST_REDIS_URL``, default ``redis://localhost:6379/15`` (database 15, so a
  developer's data in database 0 is never touched); it is flushed before each test.

Start both with ``docker compose up -d postgres redis``.
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from cryptography.fernet import Fernet
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from bughunter_api.config import Settings
from bughunter_api.main import create_app
from bughunter_api.security import Passwords
from bughunter_db.session import session_factory
from bughunter_db.testing import migrate, scratch_database, truncate_all

REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")
# A fresh encryption key for every test run: no fixed key lives in the repository.
CREDENTIALS_KEY = Fernet.generate_key().decode()
ORIGIN = "http://testclient"
PASSWORD = "correct horse battery"


class Clock:
    """A controllable clock (seconds since the epoch) for token expiry tests."""

    def __init__(self, now: float = 1_800_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture(scope="session")
async def database_url() -> AsyncIterator[str]:
    async with scratch_database("bughunter_api_test") as url:
        await migrate(url)
        yield url


@pytest.fixture(scope="session")
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(database_url)
    yield eng
    await eng.dispose()


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    client = Redis.from_url(REDIS_URL, decode_responses=True)
    await client.flushdb()
    yield client
    await client.aclose()


@pytest.fixture
async def db(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Direct database access for assertions; tables are emptied after each test."""
    async with session_factory(engine)() as s:
        yield s
    await truncate_all(engine)


@pytest.fixture(scope="session")
def passwords() -> Passwords:
    # Minimal Argon2 cost: the tests check behaviour, not hashing strength.
    return Passwords(PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def settings(database_url: str, tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        cors_origins=[ORIGIN],
        database_url=database_url,
        redis_url=REDIS_URL,
        secret_key="test-secret-" + "k" * 40,
        credentials_key=CREDENTIALS_KEY,
        screenshot_dir=tmp_path / "screenshots",
    )


@pytest.fixture
async def app(
    settings: Settings, passwords: Passwords, clock: Clock, redis: Redis, db: AsyncSession
) -> AsyncIterator[FastAPI]:
    application = create_app(settings, passwords=passwords, clock=clock)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    # https: the cookies are Secure outside development, and a client only returns those
    # over https.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as ac:
        yield ac


def csrf(client: AsyncClient) -> dict[str, str]:
    """The header a browser frontend sends: the csrf_token cookie's value."""
    return {"X-CSRF-Token": client.cookies.get("csrf_token") or ""}
