"""Accounts and sessions: /api/auth/* (FR-1, FR-2, NFR-8, NFR-9, ADR 0003)."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from bughunter_api.config import Settings
from bughunter_api.dependencies import (
    ACCESS_COOKIE,
    BAD_CSRF,
    CSRF_COOKIE,
    CSRF_HEADER,
    NOT_LOGGED_IN,
    REFRESH_COOKIE,
    AuthDep,
    CurrentUser,
    SettingsDep,
)
from bughunter_api.errors import ApiError, problem
from bughunter_api.services.auth import (
    CsrfMismatchError,
    EmailTakenError,
    InvalidCredentialsError,
    NotAuthenticatedError,
    RateLimitedError,
    RefreshRaceError,
    Session,
)
from bughunter_db import User

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_PATH = "/api/auth"  # the refresh cookie is only sent to the auth endpoints


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=254)
    # The upper bound keeps hashing cheap for absurd inputs.
    password: str = Field(min_length=10, max_length=128)


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    created_at: datetime

    @classmethod
    def of(cls, user: User) -> "UserOut":
        return cls(id=user.id, email=user.email, created_at=user.created_at)


def set_session_cookies(response: Response, session: Session, settings: Settings) -> None:
    """``access_token`` and ``refresh_token`` are httpOnly; ``csrf_token`` is readable by the
    frontend, which copies it into the X-CSRF-Token header. All are SameSite=Lax and Secure
    outside development (ADR 0003)."""
    cookies = (
        (ACCESS_COOKIE, session.access_token, settings.access_token_ttl_s, "/", True),
        (REFRESH_COOKIE, session.refresh_token, settings.refresh_token_ttl_s, REFRESH_PATH, True),
        (CSRF_COOKIE, session.csrf_token, settings.refresh_token_ttl_s, "/", False),
    )
    for name, value, max_age, path, httponly in cookies:
        response.set_cookie(
            name,
            value,
            max_age=max_age,
            path=path,
            httponly=httponly,
            secure=settings.cookie_secure,
            samesite="lax",
        )


def clear_session_cookies(response: Response, settings: Settings) -> None:
    for name, path, httponly in (
        (ACCESS_COOKIE, "/", True),
        (REFRESH_COOKIE, REFRESH_PATH, True),
        (CSRF_COOKIE, "/", False),
    ):
        response.delete_cookie(
            name, path=path, secure=settings.cookie_secure, httponly=httponly, samesite="lax"
        )


def logged_out(status: int, detail: str, settings: Settings) -> JSONResponse:
    """A problem response that also removes the (useless) session cookies."""
    response = problem(status, detail=detail)
    clear_session_cookies(response, settings)
    return response


@router.post("/register", status_code=201, summary="Create an account and start a session")
async def register(
    body: Credentials, response: Response, auth: AuthDep, settings: SettingsDep
) -> UserOut:
    try:
        session = await auth.register(body.email, body.password)
    except EmailTakenError as exc:
        raise ApiError(409, "This email is already registered.") from exc
    set_session_cookies(response, session, settings)
    return UserOut.of(session.user)


@router.post("/login", summary="Log in")
async def login(
    body: Credentials, request: Request, response: Response, auth: AuthDep, settings: SettingsDep
) -> UserOut:
    client_ip = request.client.host if request.client else "unknown"
    try:
        session = await auth.login(body.email, body.password, client_ip)
    except RateLimitedError as exc:
        raise ApiError(
            429,
            "Too many failed logins. Please wait and try again.",
            headers={"Retry-After": str(exc.retry_after_s)},
        ) from exc
    except InvalidCredentialsError as exc:
        raise ApiError(401, "Invalid email or password.") from exc
    set_session_cookies(response, session, settings)
    return UserOut.of(session.user)


@router.post("/refresh", summary="Renew the session cookies", response_model=UserOut)
async def refresh(request: Request, auth: AuthDep, settings: SettingsDep) -> Response:
    try:
        session = await auth.refresh(
            request.cookies.get(REFRESH_COOKIE), request.headers.get(CSRF_HEADER)
        )
    except NotAuthenticatedError:
        return logged_out(401, NOT_LOGGED_IN, settings)
    except CsrfMismatchError:
        return problem(403, detail=BAD_CSRF)
    except RefreshRaceError:
        # No cookie changes: they would overwrite the new cookies the browser just received.
        return problem(409, detail="The session was just refreshed. Retry the request.")
    response = JSONResponse(UserOut.of(session.user).model_dump(mode="json"))
    set_session_cookies(response, session, settings)
    return response


@router.post("/logout", status_code=204, summary="Log out and clear the session cookies")
async def logout(request: Request, auth: AuthDep, settings: SettingsDep) -> Response:
    try:
        await auth.logout(
            request.cookies.get(ACCESS_COOKIE),
            request.cookies.get(REFRESH_COOKIE),
            request.headers.get(CSRF_HEADER),
        )
    except NotAuthenticatedError:
        return logged_out(401, NOT_LOGGED_IN, settings)
    except CsrfMismatchError:
        return problem(403, detail=BAD_CSRF)
    response = Response(status_code=204)
    clear_session_cookies(response, settings)
    return response


@router.get("/me", summary="The logged-in user")
async def me(user: CurrentUser) -> UserOut:
    return UserOut.of(user)
