"""Security headers on every HTTP response (bughunter_api.headers)."""

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from bughunter_api.headers import SECURITY_HEADERS, SecurityHeaders
from tests.test_auth_api import register


def assert_secured(headers: dict[str, str] | object) -> None:
    for name, value in SECURITY_HEADERS.items():
        assert headers[name] == value, name  # type: ignore[index]


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("GET", "/api/health", 200),
        ("GET", "/api/auth/me", 401),  # a problem response
        ("GET", "/api/nowhere", 404),  # no route at all
        ("POST", "/api/projects", 403),  # refused by the CSRF middleware, before any route
    ],
)
async def test_every_response_carries_the_headers(
    client: AsyncClient, method: str, path: str, status: int
) -> None:
    response = await client.request(method, path)
    assert response.status_code == status
    assert_secured(response.headers)


async def test_a_logged_in_json_response_carries_them_too(client: AsyncClient) -> None:
    await register(client)
    response = await client.get("/api/projects")
    assert response.status_code == 200
    assert_secured(response.headers)


async def test_a_header_set_by_the_route_is_kept() -> None:
    """setdefault: a route's own value wins over the default."""

    async def framed(_request: object) -> PlainTextResponse:
        return PlainTextResponse("x", headers={"X-Frame-Options": "SAMEORIGIN"})

    app = SecurityHeaders(Starlette(routes=[Route("/x", framed)]))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://t") as http:
        response = await http.get("/x")
    assert response.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
