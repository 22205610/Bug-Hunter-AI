"""Tests run against a real PostgreSQL 17: a fresh, migrated database per test session
(see bughunter_db.testing for how the server is found)."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from bughunter_db.session import session_factory
from bughunter_db.testing import migrate, scratch_database, truncate_all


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
    await truncate_all(engine)
