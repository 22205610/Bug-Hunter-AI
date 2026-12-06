"""Shared FastAPI dependencies: settings, database session, auth service, current user."""

from collections.abc import AsyncIterator
from typing import Annotated, Any, cast

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_api.config import Settings
from bughunter_api.errors import ApiError
from bughunter_api.ratelimit import LoginLimiter
from bughunter_api.repositories.users import UserRepository
from bughunter_api.security import Tokens
from bughunter_api.services.auth import AuthService, NotAuthenticatedError
from bughunter_api.sessions import SessionStore
from bughunter_db import User

ACCESS_COOKIE = "access_token"
REFRESH_COOKIE = "refresh_token"
CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "X-CSRF-Token"
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def get_app_settings(request: Request) -> Settings:
    """Return the settings the running app was created with (see ``create_app``)."""
    return cast(Settings, request.app.state.settings)


SettingsDep = Annotated[Settings, Depends(get_app_settings)]


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        yield session


DbDep = Annotated[AsyncSession, Depends(get_db)]


def build_auth(state: Any, db: AsyncSession, settings: Settings) -> AuthService:
    """The auth service for one database session (also used by the WebSocket handshake)."""
    secret = settings.secret_key.get_secret_value()
    return AuthService(
        UserRepository(db),
        passwords=state.passwords,
        tokens=Tokens(
            secret,
            access_ttl_s=settings.access_token_ttl_s,
            refresh_ttl_s=settings.refresh_token_ttl_s,
            clock=state.clock,
        ),
        sessions=SessionStore(
            state.redis, ttl_s=settings.refresh_token_ttl_s, grace_s=settings.refresh_grace_s
        ),
        limiter=LoginLimiter(
            state.redis, max_failures=settings.login_max_failures, window_s=settings.login_window_s
        ),
        secret=secret,
        clock=state.clock,
    )


def get_auth(request: Request, db: DbDep, settings: SettingsDep) -> AuthService:
    return build_auth(request.app.state, db, settings)


AuthDep = Annotated[AuthService, Depends(get_auth)]

NOT_LOGGED_IN = "You are not logged in, or your session has expired."
BAD_CSRF = "Missing or invalid CSRF token."


async def current_user(request: Request, auth: AuthDep) -> User:
    """The logged-in user (401 otherwise). For state-changing requests the CSRF token must
    also belong to this session (403 otherwise)."""
    try:
        user, session_id = await auth.authenticate(request.cookies.get(ACCESS_COOKIE))
    except NotAuthenticatedError as exc:
        raise ApiError(401, NOT_LOGGED_IN) from exc
    if request.method in UNSAFE_METHODS and not auth.csrf_matches(
        session_id, request.headers.get(CSRF_HEADER)
    ):
        raise ApiError(403, BAD_CSRF)
    return user


CurrentUser = Annotated[User, Depends(current_user)]
