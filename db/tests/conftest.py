"""Tests run against a real PostgreSQL 17: a fresh database per test session.

Where the server is: ``TEST_DATABASE_URL`` if set (any database on the server; it is only
used to create and drop the test database), otherwise built from ``POSTGRES_USER``,
``POSTGRES_PASSWORD`` and ``POSTGRES_PORT`` (environment first, then the repository's
``.env``), on localhost. Start it with ``docker compose up -d postgres``.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from bughunter_db.migrate import alembic_config
from bughunter_db.models import Base
from bughunter_db.session import session_factory

REPO = Path(__file__).resolve().parents[2]
DOTENV_KEYS = ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_PORT")


def dotenv_postgres() -> dict[str, str]:
    """Only the POSTGRES_* lines of the repository's .env (it also holds secrets we ignore)."""
    found: dict[str, str] = {}
    env_file = REPO / ".env"
    if env_file.is_file():
        for line in env_file.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() in DOTENV_KEYS:
                found[key.strip()] = value.strip()
    return found


def server_url() -> str:
    if url := os.environ.get("TEST_DATABASE_URL"):
        return url
    dotenv = dotenv_postgres()

    def get(key: str, default: str) -> str:
        return os.environ.get(key) or dotenv.get(key) or default

    user, password = get("POSTGRES_USER", "bughunter"), get("POSTGRES_PASSWORD", "change-me")
    return (
        f"postgresql+asyncpg://{user}:{password}@localhost:{get('POSTGRES_PORT', '5432')}/postgres"
    )


@asynccontextmanager
async def scratch_database(prefix: str) -> AsyncIterator[str]:
    """Create an empty database, yield its URL, drop it afterwards."""
    server = make_url(server_url())
    name = f"{prefix}_{uuid.uuid4().hex[:12]}"
    admin = create_async_engine(server, isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as conn:
            await conn.execute(text(f'CREATE DATABASE "{name}"'))
    except OSError as exc:  # connection refused
        await admin.dispose()
        pytest.fail(
            f"PostgreSQL is not reachable at {server.render_as_string()}: {exc}. "
            "Start it with: docker compose up -d postgres"
        )
    try:
        yield server.set(database=name).render_as_string(hide_password=False)
    finally:
        async with admin.connect() as conn:
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        await admin.dispose()


async def migrate(url: str, revision: str = "head", *, down: bool = False) -> None:
    """Run Alembic in a worker thread: its env.py calls asyncio.run, which needs its own loop."""
    op = command.downgrade if down else command.upgrade
    await asyncio.to_thread(op, alembic_config(url), revision)


@pytest.fixture(scope="session")
async def database_url() -> AsyncIterator[str]:
    async with scratch_database("bughunter_test") as url:
        await migrate(url)
        yield url


@pytest.fixture(scope="session")
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(database_url)
    yield eng
    await eng.dispose()


@pytest.fixture
async def session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session on the migrated database; every table is emptied after the test."""
    async with session_factory(engine)() as s:
        yield s
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
