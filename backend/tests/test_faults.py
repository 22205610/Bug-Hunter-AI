"""Fault injection: the API when PostgreSQL or Redis cannot be reached (NFR-5).

Every operation is called with each dependency pointed at a closed port. The answer is the
documented 503 problem with Retry-After (the conftest contract check verifies body and header),
never a 500, and a request that failed this way leaves nothing half-done behind.
"""

import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bughunter_db import User
from bughunter_db.session import create_engine, session_factory
from tests.conftest import CONTRACT, csrf
from tests.test_auth_api import EMAIL, creds, register

CLOSED_REDIS = "redis://127.0.0.1:1/0"  # port 1: connection refused at once
CLOSED_DB = "postgresql+asyncpg://bughunter:unused@127.0.0.1:1/bughunter"

OPERATIONS = sorted(
    (op.method, op.template)
    for op in CONTRACT.operations
    if "503" in CONTRACT.spec["paths"][op.template][op.method]["responses"]
)
IDS = [f"{m.upper()} {p}" for m, p in OPERATIONS]


def concrete(template: str) -> str:
    return re.sub(r"\{[^}]+\}", str(uuid.uuid4()), template)


async def call(client: AsyncClient, method: str, template: str) -> int:
    body: dict[str, Any] | None = None
    if template in {"/api/auth/register", "/api/auth/login"}:
        body = creds("someone@example.com")
    elif method in {"post", "put", "patch"}:
        body = {}
    response = await client.request(method, concrete(template), json=body, headers=csrf(client))
    return response.status_code


@pytest.fixture
async def redis_down(app: FastAPI) -> AsyncIterator[None]:
    working = app.state.redis
    broken = Redis.from_url(CLOSED_REDIS, decode_responses=True)
    app.state.redis = broken
    yield
    app.state.redis = working
    await broken.aclose()


@pytest.fixture
async def db_down(app: FastAPI) -> AsyncIterator[None]:
    working = app.state.sessionmaker
    engine = create_engine(CLOSED_DB)
    app.state.sessionmaker = session_factory(engine)
    yield
    app.state.sessionmaker = working
    await engine.dispose()


def test_every_operation_but_health_documents_the_outage() -> None:
    documented = {p for _, p in OPERATIONS}
    assert "/api/health" not in documented
    assert len(OPERATIONS) == len(CONTRACT.operations) - 1


@pytest.mark.parametrize(("method", "template"), OPERATIONS, ids=IDS)
async def test_with_redis_down_every_operation_answers_503(
    client: AsyncClient, app: FastAPI, method: str, template: str
) -> None:
    await register(client)  # logged in while Redis still works
    working = app.state.redis
    app.state.redis = Redis.from_url(CLOSED_REDIS, decode_responses=True)
    try:
        assert await call(client, method, template) == 503
    finally:
        await app.state.redis.aclose()
        app.state.redis = working


# Operations that never read the database: with only PostgreSQL down they still work.
REDIS_ONLY = {("post", "/api/auth/logout"): 204}


@pytest.mark.parametrize(("method", "template"), OPERATIONS, ids=IDS)
async def test_with_the_database_down_every_operation_answers_503(
    client: AsyncClient, app: FastAPI, method: str, template: str
) -> None:
    await register(client)
    working = app.state.sessionmaker
    engine = create_engine(CLOSED_DB)
    app.state.sessionmaker = session_factory(engine)
    try:
        assert await call(client, method, template) == REDIS_ONLY.get((method, template), 503)
    finally:
        app.state.sessionmaker = working
        await engine.dispose()


async def test_the_health_check_needs_neither(
    client: AsyncClient, redis_down: None, db_down: None
) -> None:
    assert (await client.get("/api/health")).status_code == 200


async def test_a_registration_during_a_redis_outage_stores_nothing(
    client: AsyncClient, app: FastAPI, db: AsyncSession
) -> None:
    """Otherwise trying again later would say "e-mail taken" for an account nobody can use."""
    working = app.state.redis
    app.state.redis = Redis.from_url(CLOSED_REDIS, decode_responses=True)
    try:
        response = await client.post("/api/auth/register", json=creds())
        assert response.status_code == 503
        assert response.headers["retry-after"] == "5"
    finally:
        await app.state.redis.aclose()
        app.state.redis = working
    assert await db.scalar(select(func.count()).select_from(User)) == 0
    await register(client)  # once Redis is back, the same e-mail registers normally


async def test_a_registration_that_fails_in_the_database_leaves_no_session(
    client: AsyncClient, redis: Redis, db_down: None
) -> None:
    assert (await client.post("/api/auth/register", json=creds())).status_code == 503
    assert [key async for key in redis.scan_iter("bh:session:*")] == []


async def test_a_taken_email_leaves_no_session_behind(client: AsyncClient, redis: Redis) -> None:
    await register(client, EMAIL)
    sessions = {key async for key in redis.scan_iter("bh:session:*")}
    async with AsyncClient(transport=client._transport, base_url="https://test") as other:
        assert (await other.post("/api/auth/register", json=creds(EMAIL))).status_code == 409
    assert {key async for key in redis.scan_iter("bh:session:*")} == sessions


async def test_an_outage_is_logged_without_details(
    client: AsyncClient, app: FastAPI, caplog: pytest.LogCaptureFixture
) -> None:
    await register(client)
    working = app.state.redis
    app.state.redis = Redis.from_url(CLOSED_REDIS, decode_responses=True)
    try:
        assert (await client.get("/api/auth/me")).status_code == 503
    finally:
        await app.state.redis.aclose()
        app.state.redis = working
    lines = [r.getMessage() for r in caplog.records if r.name == "bughunter_api.errors"]
    assert lines == ["dependency unavailable on GET /api/auth/me: ConnectionError"]
