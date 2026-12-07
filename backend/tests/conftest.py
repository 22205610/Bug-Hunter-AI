"""Backend tests run the real app against real PostgreSQL and Redis.

- PostgreSQL: a fresh, migrated database per test session (bughunter_db.testing explains how
  the server is found); every table is emptied after each test.
- Redis: ``TEST_REDIS_URL``, default ``redis://localhost:6379/15`` (database 15, so a
  developer's data in database 0 is never touched); it is flushed before each test.

Start both with ``docker compose up -d postgres redis``.
"""

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from cryptography.fernet import Fernet
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Request, Response
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from bughunter_api.config import Settings
from bughunter_api.main import create_app
from bughunter_api.security import Passwords
from bughunter_db.session import session_factory
from bughunter_db.testing import migrate, scratch_database, truncate_all
from tests.contract import Contract

CONTRACT = Contract.load()


class ContractViolation(AssertionError):
    pass


@pytest.fixture(autouse=True, scope="session")
def _contract_checked() -> Iterator[None]:
    """Every response any test receives through the ASGI transport is checked against
    openapi.yaml; a violation fails the test that caused it (tests/contract.py)."""
    original = ASGITransport.handle_async_request

    async def checked(self: ASGITransport, request: Request) -> Response:
        response = await original(self, request)
        body = await response.aread()
        problems = CONTRACT.check(
            request.method, request.url.path, response.status_code, dict(response.headers), body
        )
        if problems:
            raise ContractViolation("; ".join(problems))
        return response

    ASGITransport.handle_async_request = checked  # type: ignore[method-assign]
    yield
    ASGITransport.handle_async_request = original  # type: ignore[method-assign]


def _full_run(config: pytest.Config) -> bool:
    """The whole suite ran: no test files named, nothing selected by -k or -m."""
    args = config.invocation_params.args
    return not any(not a.startswith("-") for a in args) and not (
        config.option.keyword or config.option.markexpr
    )


def _unproduced() -> list[tuple[str, str, str]]:
    return sorted(CONTRACT.documented() - CONTRACT.exercised)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """A full run must produce every documented response at least once."""
    if exitstatus == 0 and _full_run(session.config) and _unproduced():
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    missing = _unproduced()
    if CONTRACT.exercised and missing:
        terminalreporter.section("documented responses no test produced")
        for method, path, status in missing:
            terminalreporter.write_line(f"{method.upper():6} {path} -> {status}")
        if _full_run(terminalreporter.config):
            terminalreporter.write_line("FAILED: a full run must produce each of them once")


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
