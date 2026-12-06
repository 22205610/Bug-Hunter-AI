"""Async engine and session helpers. Callers pass the URL; this package reads no settings."""

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine as _create_async_engine


def create_engine(url: str, *, echo: bool = False) -> AsyncEngine:
    """An async engine for ``postgresql+asyncpg://`` URLs.

    ``pool_pre_ping`` drops connections the server closed (e.g. after a database restart).
    """
    return _create_async_engine(url, echo=echo, pool_pre_ping=True)


def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Sessions that keep loaded attributes after commit (needed to return them from an API)."""
    return async_sessionmaker(engine, expire_on_commit=False)
