"""Helpers for test suites that need a real PostgreSQL (db, backend and worker tests).

Where the server is: ``TEST_DATABASE_URL`` if set (any database on the server; it is only
used to create and drop scratch databases), otherwise built from ``POSTGRES_USER``,
``POSTGRES_PASSWORD`` and ``POSTGRES_PORT`` on localhost: the environment first, then the
nearest ``.env`` above the working directory. Start it with ``docker compose up -d postgres``.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from bughunter_db.migrate import alembic_config
from bughunter_db.models import Base

DOTENV_KEYS = ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_PORT")


class DatabaseUnavailableError(RuntimeError):
    """PostgreSQL could not be reached."""


def find_dotenv(start: Path | None = None) -> Path | None:
    for folder in [start or Path.cwd(), *(start or Path.cwd()).parents]:
        if (folder / ".env").is_file():
            return folder / ".env"
    return None


def dotenv_postgres(path: Path | None) -> dict[str, str]:
    """Only the POSTGRES_* lines of a .env file (it also holds secrets, which are ignored)."""
    found: dict[str, str] = {}
    if path is not None:
        for line in path.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() in DOTENV_KEYS:
                found[key.strip()] = value.strip()
    return found


def server_url(dotenv: Path | None = None) -> str:
    if url := os.environ.get("TEST_DATABASE_URL"):
        return url
    values = dotenv_postgres(dotenv or find_dotenv())

    def get(key: str, default: str) -> str:
        return os.environ.get(key) or values.get(key) or default

    user, password = get("POSTGRES_USER", "bughunter"), get("POSTGRES_PASSWORD", "change-me")
    port = get("POSTGRES_PORT", "5432")
    return f"postgresql+asyncpg://{user}:{password}@localhost:{port}/postgres"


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
        raise DatabaseUnavailableError(
            f"PostgreSQL is not reachable at {server.render_as_string()}: {exc}. "
            "Start it with: docker compose up -d postgres"
        ) from exc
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


async def truncate_all(engine: AsyncEngine) -> None:
    """Empty every table (fast reset between tests)."""
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
