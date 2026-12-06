"""Problem responses for unexpected errors, and the guard every protected endpoint gets."""

import logging

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from bughunter_api.dependencies import CurrentUser
from bughunter_api.errors import field_name
from tests.conftest import csrf
from tests.test_auth_api import assert_problem, put, register


@pytest.fixture
def routes(app: FastAPI) -> FastAPI:
    """Two throwaway endpoints, as later increments will add them."""

    @app.post("/api/test/protected")
    async def protected(user: CurrentUser) -> dict[str, str]:
        return {"email": user.email}

    @app.get("/api/test/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    return app


class TestProtectedEndpoints:
    async def test_need_a_session(self, routes: FastAPI, client: AsyncClient) -> None:
        put(client, "csrf_token", "t" * 43)
        response = await client.post("/api/test/protected", headers={"X-CSRF-Token": "t" * 43})
        assert_problem(response, 401)

    async def test_accept_the_sessions_own_csrf_token(
        self, routes: FastAPI, client: AsyncClient
    ) -> None:
        await register(client)
        response = await client.post("/api/test/protected", headers=csrf(client))
        assert response.status_code == 200

    async def test_refuse_a_planted_csrf_pair(self, routes: FastAPI, client: AsyncClient) -> None:
        async with AsyncClient(transport=ASGITransport(app=routes), base_url="https://test") as eve:
            await register(eve, "eve@example.com")
            eves_token = eve.cookies.get("csrf_token") or ""
        await register(client)
        put(client, "csrf_token", eves_token)
        response = await client.post("/api/test/protected", headers={"X-CSRF-Token": eves_token})
        assert_problem(response, 403)


async def test_unexpected_errors_are_logged_but_not_leaked(
    routes: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    transport = ASGITransport(app=routes, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="https://test") as client:
        with caplog.at_level(logging.ERROR):
            response = await client.get("/api/test/boom")
    body = assert_problem(response, 500)
    assert "secret internal detail" not in response.text
    assert body["detail"] == "Something went wrong on our side."
    assert "secret internal detail" in caplog.text


async def test_logout_with_a_corrupt_access_token_uses_the_refresh_token(
    client: AsyncClient,
) -> None:
    await register(client)
    put(client, "access_token", "corrupt")
    assert (await client.post("/api/auth/logout", headers=csrf(client))).status_code == 204


async def test_wrong_method_is_a_problem_response(client: AsyncClient) -> None:
    body = assert_problem(await client.get("/api/auth/login"), 405)
    assert body["title"] == "Method Not Allowed"


@pytest.mark.parametrize(
    ("loc", "name"),
    [(("body", "email"), "email"), (("query", "a", 0), "a.0"), (("body",), "body"), ((), "body")],
)
def test_field_names(loc: tuple[str | int, ...], name: str) -> None:
    assert field_name(loc) == name


async def test_logout_with_only_corrupt_tokens_is_401(client: AsyncClient) -> None:
    put(client, "access_token", "corrupt")
    put(client, "refresh_token", "corrupt")
    put(client, "csrf_token", "t" * 43)
    response = await client.post("/api/auth/logout", headers={"X-CSRF-Token": "t" * 43})
    assert_problem(response, 401)
