"""The served API stays inside the design-first contract (docs/architecture/openapi.yaml).

Every operation the app serves (taken from its generated OpenAPI schema) must be documented
in the contract with the same success status. The full schema comparison comes with the last
Phase 5 increment; this guards each step until then.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml

from bughunter_api.config import Settings
from bughunter_api.main import create_app
from tests.conftest import CREDENTIALS_KEY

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
