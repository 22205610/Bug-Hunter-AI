"""The served API stays inside the design-first contract (docs/architecture/openapi.yaml).

Three layers:

- Here: every operation the app serves is documented with the same success statuses, and every
  documented operation is served.
- conftest: every response any backend test receives is validated against the contract
  (status, content type, JSON body, required headers; tests/contract.py).
- Here, systematically: for every operation, the documented 401 (no session), 403 (no CSRF
  header) and 422 (malformed id or body) are produced and checked. With the rest of the suite
  this produces every documented response; a full run fails if one is never produced.
"""

import re
import uuid
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient

from bughunter_api.config import Settings
from bughunter_api.dependencies import ACCESS_COOKIE, REFRESH_COOKIE
from bughunter_api.main import create_app
from tests.conftest import CONTRACT as CHECKER
from tests.conftest import CREDENTIALS_KEY, PASSWORD, csrf
from tests.test_auth_api import creds, register

CONTRACT: dict[str, Any] = yaml.safe_load(
    (Path(__file__).resolve().parents[2] / "docs" / "architecture" / "openapi.yaml").read_text()
)
GENERATED: dict[str, Any] = create_app(
    Settings(_env_file=None, credentials_key=CREDENTIALS_KEY)
).openapi()
SERVED = [
    (method, path, op)
    for path, ops in GENERATED["paths"].items()
    for method, op in ops.items()
    if path.startswith("/api/")
]


def success_codes(op: dict[str, Any]) -> set[int]:
    return {int(code) for code in op["responses"] if 200 <= int(code) < 300}


def test_something_is_served() -> None:
    assert len(SERVED) >= 6


@pytest.mark.parametrize(("method", "path", "op"), SERVED, ids=[f"{m} {p}" for m, p, _ in SERVED])
def test_every_served_operation_is_in_the_contract(
    method: str, path: str, op: dict[str, Any]
) -> None:
    documented = CONTRACT["paths"].get(path, {}).get(method)
    assert documented is not None, f"{method.upper()} {path} is not in openapi.yaml"
    assert success_codes(op) <= success_codes(documented)


def test_auth_and_health_operations_are_all_served() -> None:
    served = {(m, p) for m, p, _ in SERVED}
    documented = {
        (method, path)
        for path, ops in CONTRACT["paths"].items()
        if path.startswith(("/api/auth/", "/api/health"))
        for method in ops
    }
    assert documented <= served, documented - served


def test_every_documented_operation_is_served() -> None:
    served = {(m, p) for m, p, _ in SERVED}
    documented = {(op.method, op.template) for op in CHECKER.operations}
    assert documented == served, documented ^ served


# --- the documented error responses, operation by operation -------------------------------

MALFORMED = "not-a-uuid"


def documents(status: str) -> list[tuple[str, str]]:
    return sorted(
        (op.method, op.template)
        for op in CHECKER.operations
        if status in CHECKER.spec["paths"][op.template][op.method]["responses"]
    )


def concrete(template: str, value: str) -> str:
    return re.sub(r"\{[^}]+\}", value, template)


def ids(cases: list[tuple[str, str]]) -> list[str]:
    return [f"{m.upper()} {p}" for m, p in cases]


async def send(client: AsyncClient, method: str, path: str, headers: dict[str, str]) -> int:
    # A minimal JSON body for operations that take one; the error must come before it matters.
    body: dict[str, Any] | None = {} if method in {"post", "put", "patch"} else None
    response = await client.request(method, path, json=body, headers=headers)
    return response.status_code


CASES_401 = [c for c in documents("401") if c != ("post", "/api/auth/login")]


@pytest.mark.parametrize(("method", "template"), CASES_401, ids=ids(CASES_401))
async def test_without_a_session_the_documented_401_is_sent(
    client: AsyncClient, method: str, template: str
) -> None:
    """A browser whose session cookies expired: it still has its CSRF cookie and sends the
    header, so the request gets past the CSRF check and is refused for the missing session."""
    await register(client)
    headers = csrf(client)
    for name in (ACCESS_COOKIE, REFRESH_COOKIE):
        client.cookies.delete(name)
    assert await send(client, method, concrete(template, str(uuid.uuid4())), headers) == 401


async def test_a_wrong_password_gets_the_documented_401(client: AsyncClient) -> None:
    await register(client)
    response = await client.post("/api/auth/login", json=creds(password="wrong " + PASSWORD))
    assert response.status_code == 401


@pytest.mark.parametrize(("method", "template"), documents("403"), ids=ids(documents("403")))
async def test_without_the_csrf_header_the_documented_403_is_sent(
    client: AsyncClient, method: str, template: str
) -> None:
    await register(client)
    path = concrete(template, str(uuid.uuid4()))
    assert await send(client, method, path, {}) == 403


CASES_422 = [c for c in documents("422") if "{" in c[1]]


@pytest.mark.parametrize(("method", "template"), CASES_422, ids=ids(CASES_422))
async def test_a_malformed_id_gets_the_documented_422(
    client: AsyncClient, method: str, template: str
) -> None:
    await register(client)
    assert await send(client, method, concrete(template, MALFORMED), csrf(client)) == 422


async def test_a_login_without_a_body_gets_the_documented_422(client: AsyncClient) -> None:
    assert (await client.post("/api/auth/login", json={})).status_code == 422
