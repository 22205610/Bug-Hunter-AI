"""FastAPI application factory.

Served with ``uvicorn --factory bughunter_api.main:create_app``: settings are read when the
server starts, not when the module is imported, so a missing secret stops the server with a
clear message and tests can build apps with their own settings.
"""

import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from bughunter_api import __version__, errors
from bughunter_api.api import auth, health, projects
from bughunter_api.config import Settings, get_settings
from bughunter_api.csrf import csrf_middleware
from bughunter_api.security import Passwords
from bughunter_db import create_engine, session_factory
from bughunter_db.crypto import CredentialCipher


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Open the database pool and the Redis client for the app's lifetime."""
    settings: Settings = app.state.settings
    engine = create_engine(settings.database_url)
    app.state.sessionmaker = session_factory(engine)
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        yield
    finally:
        await app.state.redis.aclose()
        await engine.dispose()


def create_app(
    settings: Settings | None = None,
    *,
    passwords: Passwords | None = None,
    clock: Callable[[], float] = time.time,
) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.passwords = passwords or Passwords()
    app.state.cipher = CredentialCipher(settings.credential_keys)
    app.state.clock = clock
    errors.install(app)
    # Middleware added last runs first: CORS wraps everything, so even a CSRF rejection
    # carries the CORS headers the browser needs to read it.
    app.middleware("http")(csrf_middleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(projects.router, prefix="/api")
    return app
