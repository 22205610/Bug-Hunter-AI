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
from bughunter_api.api import auth, health, live, projects, results, runs
from bughunter_api.config import Settings, get_settings
from bughunter_api.csrf import csrf_middleware
from bughunter_api.headers import SecurityHeaders
from bughunter_api.queue import ArqQueue, RunQueue
from bughunter_api.screenshots import ScreenshotStore
from bughunter_api.security import Passwords
from bughunter_db import create_engine, session_factory
from bughunter_db.crypto import CredentialCipher


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Open the database pool, the Redis client and the job queue for the app's lifetime."""
    settings: Settings = app.state.settings
    engine = create_engine(settings.database_url)
    app.state.sessionmaker = session_factory(engine)
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    queue: RunQueue | None = app.state.queue
    own_queue = queue is None
    try:
        if own_queue:
            app.state.queue = await ArqQueue.connect(settings.redis_url)
        yield
    finally:
        if own_queue and app.state.queue is not None:
            await app.state.queue.aclose()
            app.state.queue = None
        await app.state.redis.aclose()
        await engine.dispose()


def create_app(
    settings: Settings | None = None,
    *,
    passwords: Passwords | None = None,
    clock: Callable[[], float] = time.time,
    queue: RunQueue | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.passwords = passwords or Passwords()
    app.state.cipher = CredentialCipher(settings.credential_keys)
    app.state.screenshots = ScreenshotStore(settings.screenshot_dir)
    app.state.clock = clock
    app.state.queue = queue  # None: an ARQ queue is opened in lifespan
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
        # Not CORS-safelisted: without this the dashboard cannot read how long to wait (429, 503).
        expose_headers=["Retry-After"],
    )
    app.add_middleware(SecurityHeaders)  # outermost: every response, errors included
    app.include_router(health.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(projects.router, prefix="/api")
    app.include_router(runs.router, prefix="/api")
    app.include_router(results.router, prefix="/api")
    app.include_router(live.router, prefix="/api")
    return app
