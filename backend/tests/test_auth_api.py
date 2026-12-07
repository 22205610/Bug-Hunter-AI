"""/api/auth/*: US-1 and US-2 acceptance criteria and the NFR-9 attack cases, end to end
against real PostgreSQL and Redis."""

import asyncio
from http.cookies import SimpleCookie
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_api.config import Settings
from bughunter_db import User
from tests.conftest import ORIGIN, PASSWORD, Clock, csrf

EMAIL = "dana@example.com"


def creds(email: str = EMAIL, password: str = PASSWORD) -> dict[str, str]:
    return {"email": email, "password": password}


def set_cookies(response: Response) -> dict[str, SimpleCookie]:
    """Every Set-Cookie header, parsed, by cookie name."""
    parsed: dict[str, SimpleCookie] = {}
    for header in response.headers.get_list("set-cookie"):
        cookie: SimpleCookie = SimpleCookie()
        cookie.load(header)
        parsed.update({name: cookie for name in cookie})
    return parsed


def attrs(response: Response, name: str) -> dict[str, Any]:
    morsel = set_cookies(response)[name][name]
    header = next(h for h in response.headers.get_list("set-cookie") if h.startswith(name + "="))
    return {
        "value": morsel.value,
        "path": morsel["path"],
        "max_age": morsel["max-age"],
        "httponly": "httponly" in header.lower(),
        "secure": "secure" in header.lower(),
        "samesite": morsel["samesite"].lower(),
    }


def put(client: AsyncClient, name: str, value: str) -> None:
    """Replace a cookie in the client's jar, as a browser holding that value would send it.

    (``cookies.set`` without the jar's domain would add a second cookie of the same name.)
    """
    path = "/api/auth" if name == "refresh_token" else "/"
    client.cookies.delete(name)
    client.cookies.set(name, value, domain="test.local", path=path)


async def register(client: AsyncClient, email: str = EMAIL) -> Response:
    response = await client.post("/api/auth/register", json=creds(email))
    assert response.status_code == 201, response.text
    return response


async def login(client: AsyncClient, email: str = EMAIL, password: str = PASSWORD) -> Response:
    return await client.post("/api/auth/login", json=creds(email, password))


def assert_problem(response: Response, status: int) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    assert body["status"] == status
    assert body["type"] == "about:blank"
    assert body["title"]
    return body


class TestRegister:
    async def test_creates_the_account_and_logs_in(self, client: AsyncClient) -> None:
        response = await register(client)
        body = response.json()
        assert set(body) == {"id", "email", "created_at"}
        assert body["email"] == EMAIL
        assert set(set_cookies(response)) == {"access_token", "refresh_token", "csrf_token"}
        me = await client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json() == body

    async def test_stores_only_an_argon2_hash(self, client: AsyncClient, db: AsyncSession) -> None:
        await register(client)
        user = await db.scalar(select(User))
        assert user is not None
        assert user.password_hash.startswith("$argon2id$")
        assert PASSWORD not in user.password_hash

    async def test_the_response_never_contains_the_password(self, client: AsyncClient) -> None:
        response = await register(client)
        assert PASSWORD not in response.text
        assert all(PASSWORD not in h for h in response.headers.values())

    @pytest.mark.parametrize("email", [EMAIL, "DANA@Example.COM", "Dana@example.com"])
    async def test_an_email_can_register_only_once_ignoring_case(
        self, client: AsyncClient, db: AsyncSession, email: str
    ) -> None:
        await register(client)
        response = await client.post("/api/auth/register", json=creds(email))
        assert assert_problem(response, 409)["detail"] == "This email is already registered."
        assert len((await db.scalars(select(User))).all()) == 1

    @pytest.mark.parametrize(
        ("payload", "field"),
        [
            ({"email": EMAIL, "password": "short6"}, "password"),
            ({"email": EMAIL, "password": "x" * 129}, "password"),
            ({"email": "not-an-email", "password": PASSWORD}, "email"),
            ({"email": "a@" + "b" * 250 + ".com", "password": PASSWORD}, "email"),
            ({"password": PASSWORD}, "email"),
            ({"email": EMAIL}, "password"),
            ({"email": EMAIL, "password": PASSWORD, "is_admin": True}, "is_admin"),
        ],
    )
    async def test_invalid_input_is_rejected_field_by_field(
        self, client: AsyncClient, db: AsyncSession, payload: dict[str, Any], field: str
    ) -> None:
        response = await client.post("/api/auth/register", json=payload)
        body = assert_problem(response, 422)
        assert field in {e["field"] for e in body["errors"]}
        assert (await db.scalar(select(User))) is None
        assert "short6" not in response.text  # submitted values are never echoed

    async def test_password_boundaries(self, client: AsyncClient) -> None:
        ok10 = await client.post("/api/auth/register", json=creds("a@x.io", "x" * 10))
        ok128 = await client.post("/api/auth/register", json=creds("b@x.io", "x" * 128))
        too_short = await client.post("/api/auth/register", json=creds("c@x.io", "x" * 9))
        assert (ok10.status_code, ok128.status_code, too_short.status_code) == (201, 201, 422)

    async def test_malformed_json_is_a_problem_response(self, client: AsyncClient) -> None:
        response = await client.post(
            "/api/auth/register", content=b"{not json", headers={"content-type": "application/json"}
        )
        assert_problem(response, 422)


class TestCookies:
    async def test_session_cookie_flags_follow_adr_0003(
        self, client: AsyncClient, settings: Settings
    ) -> None:
        response = await register(client)
        access = attrs(response, "access_token")
        refresh = attrs(response, "refresh_token")
        token = attrs(response, "csrf_token")
        assert access | {"value": None} == {
            "value": None,
            "path": "/",
            "max_age": str(settings.access_token_ttl_s),
            "httponly": True,
            "secure": True,
            "samesite": "lax",
        }
        assert refresh["path"] == "/api/auth"  # only sent to the auth endpoints
        assert refresh["httponly"]
        assert refresh["secure"]
        assert refresh["max_age"] == str(settings.refresh_token_ttl_s)
        assert not token["httponly"]  # the frontend must read it
        assert token["secure"]
        assert token["samesite"] == "lax"

    async def test_cookies_are_not_secure_in_development(
        self, app: FastAPI, settings: Settings
    ) -> None:
        app.state.settings = settings.model_copy(update={"environment": "development"})
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            response = await register(c)
        assert not attrs(response, "access_token")["secure"]
        assert attrs(response, "access_token")["httponly"]


class TestLogin:
    async def test_valid_credentials_start_a_session(
        self, client: AsyncClient, db: AsyncSession
    ) -> None:
        await register(client)
        client.cookies.clear()
        response = await login(client, "DANA@example.com")
        assert response.status_code == 200
        assert response.json()["email"] == EMAIL
        assert (await client.get("/api/auth/me")).status_code == 200
        user = await db.scalar(select(User))
        assert user is not None
        assert user.last_login_at is not None

    @pytest.mark.parametrize(
        ("email", "password"), [(EMAIL, "wrong password!"), ("nobody@example.com", PASSWORD)]
    )
    async def test_failures_get_one_generic_message(
        self, client: AsyncClient, email: str, password: str
    ) -> None:
        await register(client)
        client.cookies.clear()
        body = assert_problem(await login(client, email, password), 401)
        assert body["detail"] == "Invalid email or password."
        assert "set-cookie" not in (await login(client, email, password)).headers

    async def test_unknown_email_still_hashes_to_hide_who_has_an_account(
        self, client: AsyncClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[str] = []
        original = app.state.passwords.verify_dummy

        def spy(password: str) -> bool:
            calls.append(password)
            return bool(original(password))

        monkeypatch.setattr(app.state.passwords, "verify_dummy", spy)
        await login(client, "nobody@example.com", "some password")
        assert calls == ["some password"]

    async def test_upgrades_a_weak_hash_on_login(
        self, client: AsyncClient, app: FastAPI, db: AsyncSession
    ) -> None:
        from argon2 import PasswordHasher

        from bughunter_api.security import Passwords

        await register(client)
        user = await db.scalar(select(User))
        assert user is not None
        old_hash = user.password_hash
        app.state.passwords = Passwords(PasswordHasher(time_cost=2, memory_cost=16, parallelism=1))
        assert (await login(client)).status_code == 200
        await db.refresh(user)
        assert user.password_hash != old_hash
        assert "t=2" in user.password_hash


class TestRateLimit:
    async def fail(self, client: AsyncClient, times: int, email: str = EMAIL) -> None:
        for _ in range(times):
            assert (await login(client, email, "wrong password!")).status_code == 401

    async def test_ten_failures_in_a_minute_block_further_logins(self, client: AsyncClient) -> None:
        await register(client)
        await self.fail(client, 10)
        response = await login(client)  # even the right password
        body = assert_problem(response, 429)
        assert "Too many failed logins" in body["detail"]
        assert 1 <= int(response.headers["retry-after"]) <= 60

    async def test_nine_failures_do_not_block(self, client: AsyncClient) -> None:
        await register(client)
        await self.fail(client, 9)
        assert (await login(client)).status_code == 200

    async def test_success_resets_the_email_counter(self, client: AsyncClient) -> None:
        await register(client)
        await self.fail(client, 9)
        assert (await login(client)).status_code == 200
        await self.fail(client, 0)
        # The IP counter still has 9; one more failure from this IP reaches 10.
        await self.fail(client, 1, "other@example.com")
        assert (await login(client)).status_code == 429

    async def test_the_block_ends_with_the_window(self, client: AsyncClient, redis: Redis) -> None:
        await register(client)
        await self.fail(client, 10)
        assert (await login(client)).status_code == 429
        for key in await redis.keys("bh:login-failures:*"):
            await redis.expire(key, 1)
        await asyncio.sleep(1.1)
        assert (await login(client)).status_code == 200

    async def test_failures_against_one_email_from_many_ips_are_limited(
        self, app: FastAPI, client: AsyncClient
    ) -> None:
        await register(client)
        for i in range(10):
            transport = ASGITransport(app=app, client=(f"10.0.0.{i}", 1234))
            async with AsyncClient(transport=transport, base_url="https://test") as other:
                assert (await login(other, password="wrong password!")).status_code == 401
        assert (await login(client)).status_code == 429

    async def test_redis_keys_do_not_contain_the_email(
        self, client: AsyncClient, redis: Redis
    ) -> None:
        await self.fail(client, 1)
        keys = await redis.keys("bh:login-failures:*")
        assert len(keys) == 2
        assert all("dana" not in k for k in keys)


class TestMe:
    async def test_needs_a_session(self, client: AsyncClient) -> None:
        body = assert_problem(await client.get("/api/auth/me"), 401)
        assert "not logged in" in body["detail"]

    async def test_access_token_expires_after_15_minutes(
        self, client: AsyncClient, clock: Clock
    ) -> None:
        await register(client)
        clock.advance(15 * 60 - 1)
        assert (await client.get("/api/auth/me")).status_code == 200
        clock.advance(1)
        assert (await client.get("/api/auth/me")).status_code == 401

    @pytest.mark.parametrize("token", ["garbage", "a.b.c", ""])
    async def test_rejects_forged_tokens(self, client: AsyncClient, token: str) -> None:
        put(client, "access_token", token)
        assert (await client.get("/api/auth/me")).status_code == 401

    async def test_a_refresh_token_is_not_an_access_token(self, client: AsyncClient) -> None:
        response = await register(client)
        client.cookies.clear()
        put(client, "access_token", attrs(response, "refresh_token")["value"])
        assert (await client.get("/api/auth/me")).status_code == 401

    async def test_deleted_account_loses_its_session(
        self, client: AsyncClient, db: AsyncSession, redis: Redis
    ) -> None:
        await register(client)
        user = await db.scalar(select(User))
        await db.delete(user)
        await db.commit()
        assert (await client.get("/api/auth/me")).status_code == 401
        assert await redis.keys("bh:session:*") == []


class TestLogout:
    async def test_clears_cookies_and_ends_the_session_at_once(self, client: AsyncClient) -> None:
        response = await register(client)
        stolen_access = attrs(response, "access_token")["value"]
        out = await client.post("/api/auth/logout", headers=csrf(client))
        assert out.status_code == 204
        for name in ("access_token", "refresh_token", "csrf_token"):
            assert attrs(out, name)["max_age"] == "0"
        assert (await client.get("/api/auth/me")).status_code == 401
        # A copy of the access token taken before logout no longer works either.
        put(client, "access_token", stolen_access)
        assert (await client.get("/api/auth/me")).status_code == 401

    async def test_needs_the_csrf_header(self, client: AsyncClient) -> None:
        await register(client)
        body = assert_problem(await client.post("/api/auth/logout"), 403)
        assert "CSRF" in body["detail"]
        assert (await client.get("/api/auth/me")).status_code == 200  # still logged in

    async def test_header_must_equal_the_cookie(self, client: AsyncClient) -> None:
        await register(client)
        response = await client.post("/api/auth/logout", headers={"X-CSRF-Token": "x" * 43})
        assert_problem(response, 403)

    async def test_a_planted_cookie_and_header_pair_is_rejected(
        self, app: FastAPI, client: AsyncClient
    ) -> None:
        """An attacker who can set a cookie (e.g. from a subdomain) sets csrf_token to the
        value of *their own* session and sends the same header: it must not pass."""
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="https://test") as attacker:
            await register(attacker, "eve@example.com")
            attackers_token = attacker.cookies.get("csrf_token") or ""
        await register(client)
        put(client, "csrf_token", attackers_token)
        assert [c.value for c in client.cookies.jar if c.name == "csrf_token"] == [attackers_token]
        response = await client.post("/api/auth/logout", headers={"X-CSRF-Token": attackers_token})
        assert_problem(response, 403)
        assert (await client.get("/api/auth/me")).status_code == 200  # still logged in

    async def test_works_with_an_expired_access_token(
        self, client: AsyncClient, clock: Clock
    ) -> None:
        response = await register(client)
        kept = {n: attrs(response, n)["value"] for n in ("refresh_token", "csrf_token")}
        clock.advance(16 * 60)
        assert (await client.post("/api/auth/logout", headers=csrf(client))).status_code == 204
        for name, value in kept.items():  # a copy of the cookies taken before logout
            put(client, name, value)
        assert (await client.post("/api/auth/refresh", headers=csrf(client))).status_code == 401

    async def test_without_a_session_is_401_and_clears_cookies(self, client: AsyncClient) -> None:
        put(client, "csrf_token", "t" * 43)
        response = await client.post("/api/auth/logout", headers={"X-CSRF-Token": "t" * 43})
        assert_problem(response, 401)
        assert attrs(response, "csrf_token")["max_age"] == "0"


class TestRefresh:
    async def test_renews_both_tokens(self, client: AsyncClient, clock: Clock) -> None:
        first = await register(client)
        clock.advance(20 * 60)  # access token expired
        assert (await client.get("/api/auth/me")).status_code == 401
        response = await client.post("/api/auth/refresh", headers=csrf(client))
        assert response.status_code == 200
        assert response.json()["email"] == EMAIL
        assert attrs(response, "refresh_token")["value"] != attrs(first, "refresh_token")["value"]
        assert attrs(response, "csrf_token")["value"] == attrs(first, "csrf_token")["value"]
        assert (await client.get("/api/auth/me")).status_code == 200

    async def test_needs_the_csrf_header(self, client: AsyncClient) -> None:
        await register(client)
        assert_problem(await client.post("/api/auth/refresh"), 403)

    async def test_a_planted_csrf_pair_is_rejected(self, app: FastAPI, client: AsyncClient) -> None:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as eve:
            await register(eve, "eve@example.com")
            eves_token = eve.cookies.get("csrf_token") or ""
        await register(client)
        put(client, "csrf_token", eves_token)
        response = await client.post("/api/auth/refresh", headers={"X-CSRF-Token": eves_token})
        assert_problem(response, 403)

    async def test_reusing_a_replaced_refresh_token_ends_the_session(
        self, client: AsyncClient, clock: Clock
    ) -> None:
        stolen = attrs(await register(client), "refresh_token")["value"]
        assert (await client.post("/api/auth/refresh", headers=csrf(client))).status_code == 200
        clock.advance(60)  # past the grace period: this is a replay, not a parallel tab
        legit = client.cookies.get("refresh_token", path="/api/auth")
        legit_access = client.cookies.get("access_token") or ""
        token = csrf(client)
        put(client, "refresh_token", stolen)
        assert (await client.post("/api/auth/refresh", headers=token)).status_code == 401
        # The whole session is gone, for the thief and for the real user.
        put(client, "csrf_token", token["X-CSRF-Token"])
        put(client, "refresh_token", legit or "")
        assert (await client.post("/api/auth/refresh", headers=token)).status_code == 401
        put(client, "access_token", legit_access)  # still within its 15 minutes
        assert (await client.get("/api/auth/me")).status_code == 401

    async def test_two_tabs_refreshing_together_keep_the_session(self, client: AsyncClient) -> None:
        old = attrs(await register(client), "refresh_token")["value"]
        assert (await client.post("/api/auth/refresh", headers=csrf(client))).status_code == 200
        new = client.cookies.get("refresh_token", path="/api/auth")
        # The second tab's request still carried the old token (within the grace period).
        put(client, "refresh_token", old)
        raced = await client.post("/api/auth/refresh", headers=csrf(client))
        assert_problem(raced, 409)
        assert "set-cookie" not in raced.headers  # the new cookies are left alone
        put(client, "refresh_token", new or "")
        assert (await client.post("/api/auth/refresh", headers=csrf(client))).status_code == 200

    async def test_an_access_token_cannot_refresh(self, client: AsyncClient) -> None:
        response = await register(client)
        put(client, "refresh_token", attrs(response, "access_token")["value"])
        assert (await client.post("/api/auth/refresh", headers=csrf(client))).status_code == 401

    async def test_without_a_refresh_token(self, client: AsyncClient) -> None:
        put(client, "csrf_token", "t" * 43)
        response = await client.post("/api/auth/refresh", headers={"X-CSRF-Token": "t" * 43})
        assert_problem(response, 401)

    async def test_the_session_expires_after_the_refresh_lifetime(
        self, client: AsyncClient, clock: Clock, settings: Settings
    ) -> None:
        await register(client)
        clock.advance(settings.refresh_token_ttl_s)
        assert (await client.post("/api/auth/refresh", headers=csrf(client))).status_code == 401


class TestSessionsAreIndependent:
    async def test_logging_out_one_device_keeps_the_other(
        self, app: FastAPI, client: AsyncClient
    ) -> None:
        await register(client)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as phone:
            assert (await login(phone)).status_code == 200
            assert (await phone.post("/api/auth/logout", headers=csrf(phone))).status_code == 204
            assert (await phone.get("/api/auth/me")).status_code == 401
        assert (await client.get("/api/auth/me")).status_code == 200


class TestCors:
    async def test_credentialed_requests_from_the_frontend_origin(
        self, client: AsyncClient
    ) -> None:
        response = await client.post("/api/auth/login", json=creds(), headers={"Origin": ORIGIN})
        assert response.headers["access-control-allow-origin"] == ORIGIN
        assert response.headers["access-control-allow-credentials"] == "true"

    async def test_the_frontend_can_read_retry_after(self, client: AsyncClient) -> None:
        response = await client.post("/api/auth/login", json=creds(), headers={"Origin": ORIGIN})
        assert response.headers["access-control-expose-headers"] == "Retry-After"

    async def test_a_csrf_rejection_is_readable_by_the_frontend(self, client: AsyncClient) -> None:
        response = await client.post("/api/auth/logout", headers={"Origin": ORIGIN})
        assert response.status_code == 403
        assert response.headers["access-control-allow-origin"] == ORIGIN

    async def test_other_origins_get_no_cors_headers(self, client: AsyncClient) -> None:
        response = await client.post(
            "/api/auth/login", json=creds(), headers={"Origin": "https://evil.example"}
        )
        assert "access-control-allow-origin" not in response.headers
