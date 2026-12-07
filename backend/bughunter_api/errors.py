"""Errors as RFC 9457 problem details (``application/problem+json``), the API's only error shape.

Responses never echo submitted values: a validation error names the field and the rule only,
so a mistyped password never appears in a response or a log.
"""

import logging
import socket
from http import HTTPStatus
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger(__name__)

PROBLEM_JSON = "application/problem+json"


class ApiError(Exception):
    """Raised by routers to send a problem response."""

    def __init__(
        self,
        status: int,
        detail: str | None = None,
        *,
        title: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail or title or HTTPStatus(status).phrase)
        self.status = status
        self.title = title or HTTPStatus(status).phrase
        self.detail = detail
        self.headers = headers


def problem(
    status: int,
    title: str | None = None,
    detail: str | None = None,
    *,
    errors: list[dict[str, str]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": "about:blank",
        "title": title or HTTPStatus(status).phrase,
        "status": status,
    }
    if detail:
        body["detail"] = detail
    if errors is not None:
        body["errors"] = errors
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers)


def field_name(loc: tuple[int | str, ...]) -> str:
    """``("body", "email")`` -> ``"email"``; ``("query", "limit")`` -> ``"limit"``."""
    parts = [str(p) for p in loc]
    if parts and parts[0] in {"body", "query", "path", "header", "cookie"}:
        parts = parts[1:]
    return ".".join(parts) or "body"


# Starlette registers handlers as taking any Exception; each is only called for its own type.


async def on_api_error(_request: Request, exc: Exception) -> JSONResponse:
    exc = cast(ApiError, exc)
    return problem(exc.status, exc.title, exc.detail, headers=exc.headers)


async def on_http_error(_request: Request, exc: Exception) -> JSONResponse:
    exc = cast(StarletteHTTPException, exc)
    detail: str | None = exc.detail if isinstance(exc.detail, str) else None
    if detail == HTTPStatus(exc.status_code).phrase:
        detail = None
    headers = dict(exc.headers) if exc.headers else None
    return problem(exc.status_code, detail=detail, headers=headers)


async def on_validation_error(_request: Request, exc: Exception) -> JSONResponse:
    exc = cast(RequestValidationError, exc)
    errors = [{"field": field_name(tuple(e["loc"])), "message": e["msg"]} for e in exc.errors()]
    return problem(422, "Validation failed", "The request is invalid.", errors=errors)


# A dependency (PostgreSQL or Redis) cannot be reached: the request may succeed in a moment,
# so the client gets 503 with Retry-After instead of a 500 (NFR-5).
UNAVAILABLE: tuple[type[Exception], ...] = (
    RedisConnectionError,
    RedisTimeoutError,
    OperationalError,  # the database refused or dropped the connection
    InterfaceError,
    PoolTimeoutError,  # no free connection in the pool
    ConnectionError,  # e.g. connection refused while opening a new connection
    TimeoutError,
    socket.gaierror,  # the host name does not resolve
)
UNAVAILABLE_RETRY_AFTER_S = "5"


async def on_unavailable(request: Request, exc: Exception) -> JSONResponse:
    log.warning(
        "dependency unavailable on %s %s: %s", request.method, request.url.path, type(exc).__name__
    )
    return problem(
        503,
        detail="A service the API depends on cannot be reached. Try again in a few seconds.",
        headers={"Retry-After": UNAVAILABLE_RETRY_AFTER_S},
    )


async def on_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    log.exception("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return problem(500, detail="Something went wrong on our side.")


def install(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, on_api_error)
    app.add_exception_handler(StarletteHTTPException, on_http_error)
    app.add_exception_handler(RequestValidationError, on_validation_error)
    for unavailable in UNAVAILABLE:
        app.add_exception_handler(unavailable, on_unavailable)
    app.add_exception_handler(Exception, on_unexpected_error)
