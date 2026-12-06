"""CSRF protection, first line (ADR 0003): every state-changing API request must send the
``X-CSRF-Token`` header equal to the ``csrf_token`` cookie, which another site cannot read.

The second line is in the auth code: the token must also belong to the caller's session.
Register and login are exempt: there is no session yet, and SameSite=Lax cookies cover them.
"""

from collections.abc import Awaitable, Callable

from fastapi import Request, Response

from bughunter_api.dependencies import BAD_CSRF, CSRF_COOKIE, CSRF_HEADER, UNSAFE_METHODS
from bughunter_api.errors import problem
from bughunter_api.security import same

EXEMPT = frozenset({"/api/auth/register", "/api/auth/login"})


def needs_token(request: Request) -> bool:
    path = request.url.path
    return request.method in UNSAFE_METHODS and path.startswith("/api/") and path not in EXEMPT


async def csrf_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    if needs_token(request) and not same(
        request.headers.get(CSRF_HEADER), request.cookies.get(CSRF_COOKIE)
    ):
        return problem(403, detail=BAD_CSRF)
    return await call_next(request)
