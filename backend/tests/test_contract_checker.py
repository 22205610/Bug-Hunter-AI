"""The contract checker itself: each kind of violation is caught (positive controls for the
contract validation every other test runs through)."""

import json
from typing import Any

import pytest

from tests.contract import Contract, _local_file, pointer

SPEC: dict[str, Any] = {
    "openapi": "3.1.0",
    "paths": {
        "/api/things/{id}": {
            "get": {
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/Thing"}}
                        },
                    },
                    "404": {"$ref": "#/components/responses/NotFound"},
                    "429": {
                        "description": "slow down",
                        "headers": {"Retry-After": {"required": True, "schema": {}}},
                    },
                }
            },
            "delete": {"responses": {"204": {"description": "gone"}}},
        },
        "/api/things/{id}/picture": {
            "get": {"responses": {"200": {"description": "jpeg", "content": {"image/jpeg": {}}}}}
        },
        "/api/things/mine": {"get": {"responses": {"2XX": {"description": "any success"}}}},
    },
    "components": {
        "schemas": {
            "Thing": {
                "type": "object",
                "required": ["id"],
                "properties": {"id": {"type": "string", "format": "uuid"}},
            }
        },
        "responses": {
            "NotFound": {
                "description": "missing",
                "content": {"application/problem+json": {"schema": {"type": "object"}}},
            }
        },
    },
}
JSON = {"content-type": "application/json"}
ID = "8b0e7d7e-1f7a-4d43-9a4e-2f4c1b1d9a10"


@pytest.fixture
def contract() -> Contract:
    return Contract(SPEC)


def check(contract: Contract, method: str, path: str, status: int, headers: Any, body: Any) -> Any:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return contract.check(method, path, status, headers, raw)


def test_a_conforming_response_passes(contract: Contract) -> None:
    assert check(contract, "GET", f"/api/things/{ID}", 200, JSON, {"id": ID}) == []
    assert ("get", "/api/things/{id}", "200") in contract.exercised


@pytest.mark.parametrize(
    ("status", "headers", "body", "problem"),
    [
        (500, JSON, {}, "status 500 is not documented"),
        (200, {"content-type": "text/html"}, b"<p>", "content type 'text/html' not in"),
        (200, JSON, {"name": "x"}, "'id' is a required property"),
        (200, JSON, {"id": "not-a-uuid"}, "is not a 'uuid'"),
        (200, JSON, b"{not json", "the body is not JSON"),
        (429, {}, b"", "header Retry-After is missing"),
    ],
)
def test_each_violation_is_reported(
    contract: Contract, status: int, headers: Any, body: Any, problem: str
) -> None:
    problems = check(contract, "GET", f"/api/things/{ID}", status, headers, body)
    assert any(problem in p for p in problems), problems


def test_a_shared_response_is_followed_through_its_reference(contract: Contract) -> None:
    problem_json = {"content-type": "application/problem+json"}
    assert check(contract, "GET", f"/api/things/{ID}", 404, problem_json, {"title": "x"}) == []
    assert check(contract, "GET", f"/api/things/{ID}", 404, problem_json, []) != []


def test_a_response_documented_without_a_body_must_be_empty(contract: Contract) -> None:
    assert check(contract, "DELETE", f"/api/things/{ID}", 204, {}, b"") == []
    assert check(contract, "DELETE", f"/api/things/{ID}", 204, {}, b"x") == [
        "DELETE /api/things/{id} -> 204: documented without a body, but one was sent"
    ]


def test_binary_bodies_are_checked_by_content_type_only(contract: Contract) -> None:
    jpeg = {"content-type": "image/jpeg"}
    assert check(contract, "GET", f"/api/things/{ID}/picture", 200, jpeg, b"\xff\xd8") == []


def test_literal_paths_win_and_status_ranges_match(contract: Contract) -> None:
    assert contract.find("GET", "/api/things/mine") is not None
    assert contract.find("GET", "/api/things/mine").template == "/api/things/mine"  # type: ignore[union-attr]
    assert check(contract, "GET", "/api/things/mine", 204, {}, b"") == []
    assert ("get", "/api/things/mine", "2XX") in contract.exercised


def test_paths_and_methods_outside_the_contract_are_not_checked(contract: Contract) -> None:
    assert check(contract, "GET", "/api/elsewhere", 500, {}, b"") == []
    assert check(contract, "POST", f"/api/things/{ID}", 500, {}, b"") == []


def test_documented_lists_every_response(contract: Contract) -> None:
    assert ("delete", "/api/things/{id}", "204") in contract.documented()
    assert len(contract.documented()) == 6


def test_pointers_escape_slashes_tildes_and_braces() -> None:
    assert pointer("paths", "/a/{id}", "x~y") == "/paths/~1a~1%7Bid%7D/x~0y"


def test_the_real_contract_resolves_its_external_schemas() -> None:
    contract = Contract.load()
    event = {"run_id": ID, "seq": 0}  # seq starts at 1, so this is invalid
    problems = contract.check(
        "GET", f"/api/runs/{ID}/events", 200, JSON, json.dumps({"items": [event]}).encode()
    )
    assert problems
    assert all("Unresolvable" not in p for p in problems)


@pytest.mark.parametrize(
    "uri", ["https://example.com/x.json", "file:///etc/passwd", "file:///tmp/x.schema.json"]
)
def test_only_local_schema_files_are_loaded(uri: str) -> None:
    with pytest.raises(ValueError, match="only"):
        _local_file(uri)
