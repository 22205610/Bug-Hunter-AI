"""Tests for scripts/check_design.py: the real design passes, and each planted mistake is caught."""

import copy
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_design as cdg
import check_docs as cd


@pytest.fixture
def spec() -> dict[str, Any]:
    return yaml.safe_load(cdg.OPENAPI.read_text())


@pytest.fixture
def known() -> set[str]:
    srs = cd.parse_srs(cd.SRS.read_text(), [])
    return set(srs.fr) | set(srs.nfr)


@pytest.fixture
def arch_copy(tmp_path: Path) -> Path:
    """A writable copy of docs/architecture for mutation tests."""
    dest = tmp_path / "architecture"
    shutil.copytree(cdg.ARCH, dest)
    return dest


def openapi_errors(spec: dict[str, Any], known: set[str]) -> list[str]:
    errors: list[str] = []
    cdg.check_openapi(spec, cdg.OPENAPI.resolve().as_uri(), known, errors)
    return errors


def assert_caught(errors: list[str], fragment: str) -> None:
    assert any(fragment in e for e in errors), f"expected {fragment!r} in {errors}"


# --------------------------------------------------------------------------- happy path


def test_real_design_passes() -> None:
    errors, stats = cdg.run_checks()
    assert errors == []
    assert stats["operations"] >= 20
    assert stats["examples"] >= 30


# --------------------------------------------------------------------------- OpenAPI


def test_invalid_openapi_caught(spec: dict[str, Any], known: set[str]) -> None:
    spec["paths"]["/api/health"]["get"]["responses"] = "nope"
    assert_caught(openapi_errors(spec, known), "not valid OpenAPI")


def test_broken_external_ref_caught(spec: dict[str, Any], known: set[str]) -> None:
    spec["components"]["schemas"]["Step"]["properties"]["action"] = {
        "$ref": "./schemas/missing.schema.json"
    }
    assert_caught(openapi_errors(spec, known), "not valid OpenAPI")


def test_missing_x_requirements_caught(spec: dict[str, Any], known: set[str]) -> None:
    del spec["paths"]["/api/auth/me"]["get"]["x-requirements"]
    assert_caught(openapi_errors(spec, known), "GET /api/auth/me: missing x-requirements")


def test_unknown_requirement_caught(spec: dict[str, Any], known: set[str]) -> None:
    spec["paths"]["/api/auth/me"]["get"]["x-requirements"] = ["FR-404"]
    assert_caught(openapi_errors(spec, known), "unknown FR-404")


def test_duplicate_operation_id_caught(spec: dict[str, Any], known: set[str]) -> None:
    spec["paths"]["/api/auth/me"]["get"]["operationId"] = "getHealth"
    # The OpenAPI validator itself rejects duplicates; our own check is a second line of defence.
    assert_caught(openapi_errors(spec, known), "Operation ID 'getHealth'")
    assert_caught(openapi_errors(spec, known), "is not unique")


def test_missing_tags_caught(spec: dict[str, Any], known: set[str]) -> None:
    del spec["paths"]["/api/auth/me"]["get"]["tags"]
    assert_caught(openapi_errors(spec, known), "GET /api/auth/me: missing tags")


def test_uncovered_api_requirement_caught(spec: dict[str, Any], known: set[str]) -> None:
    mutated = copy.deepcopy(spec)
    del mutated["paths"]["/api/runs/{runId}/cancel"]
    assert_caught(openapi_errors(mutated, known), "FR-9 is API-facing but no operation lists it")


# --------------------------------------------------------------------------- JSON Schemas


def test_invalid_schema_caught(arch_copy: Path) -> None:
    path = arch_copy / "schemas/findings.schema.json"
    schema = json.loads(path.read_text())
    schema["properties"]["findings"]["type"] = "list"  # not a JSON Schema type
    path.write_text(json.dumps(schema))
    errors: list[str] = []
    cdg.check_schemas(arch_copy, errors)
    assert_caught(errors, "findings.schema.json: invalid schema")


def test_valid_example_that_fails_is_caught(arch_copy: Path) -> None:
    path = arch_copy / "examples/action/valid/click.json"
    path.write_text(json.dumps({"type": "click", "reasoning": "no element"}))
    errors: list[str] = []
    cdg.check_schemas(arch_copy, errors)
    assert_caught(errors, "action/valid/click.json is rejected")


def test_invalid_example_that_passes_is_caught(arch_copy: Path) -> None:
    path = arch_copy / "examples/action/invalid/unknown-type.json"
    path.write_text(json.dumps({"type": "back", "reasoning": "now valid"}))
    errors: list[str] = []
    cdg.check_schemas(arch_copy, errors)
    assert_caught(errors, "action/invalid/unknown-type.json is accepted")


def test_schema_without_examples_caught(arch_copy: Path) -> None:
    shutil.rmtree(arch_copy / "examples/findings/invalid")
    errors: list[str] = []
    cdg.check_schemas(arch_copy, errors)
    assert_caught(errors, "findings: no invalid examples")


@pytest.mark.parametrize("length", [10_000, 10_001])
def test_action_text_length_limit(length: int) -> None:
    schema = json.loads((cdg.ARCH / "schemas/action.schema.json").read_text())
    action = {
        "type": "type",
        "element_id": "e-0b9d4e",
        "text": "A" * length,
        "reasoning": "long input",
    }
    assert cdg.Draft202012Validator(schema).is_valid(action) is (length <= 10_000)


def test_format_checks_are_active() -> None:
    """Without the format extras, bad uuids/timestamps would silently pass."""
    schema = json.loads((cdg.ARCH / "schemas/run-event.schema.json").read_text())
    validator = cdg.Draft202012Validator(schema, format_checker=cdg.FormatChecker())
    event = json.loads((cdg.ARCH / "examples/run-event/valid/status-running.json").read_text())
    assert validator.is_valid(event)
    assert not validator.is_valid({**event, "run_id": "not-a-uuid"})
    assert not validator.is_valid({**event, "ts": "yesterday"})


# --------------------------------------------------------------------------- data model


def test_entity_without_dictionary_caught() -> None:
    text = cdg.DATA_MODEL.read_text().replace("### run_events", "### events_log")
    errors: list[str] = []
    cdg.check_data_model(text, errors)
    assert_caught(errors, "entity 'run_events' has no data-dictionary section")
    assert_caught(errors, "dictionary section 'events_log' is not in the ERD")


def test_missing_erd_caught() -> None:
    errors: list[str] = []
    cdg.check_data_model("# no diagram", errors)
    assert_caught(errors, "no erDiagram found")


# --------------------------------------------------------------------------- anchors


@pytest.mark.parametrize(
    ("heading", "anchor"),
    [
        ("2. Run lifecycle", "2-run-lifecycle"),
        ("9. Detection, severity and deduplication", "9-detection-severity-and-deduplication"),
        ("Epic A: Accounts and access", "epic-a-accounts-and-access"),
        ("US-1: Register an account", "us-1-register-an-account"),
        ("`code` and **bold**", "code-and-bold"),
        ("Measure the agent (evaluation)", "measure-the-agent-evaluation"),  # parentheses kept
        ("See [ADR 0002](adr/0002.md) here", "see-adr-0002-here"),  # a link keeps its text
    ],
)
def test_github_anchor(heading: str, anchor: str) -> None:
    assert cd.github_anchor(heading) == anchor


def test_missing_anchor_caught() -> None:
    doc = cd.ROOT / "docs" / "_tmp_anchor_test.md"
    try:
        doc.write_text(
            "# Title\n\n## Real section\n\n```bash\n# not a heading\n```\n"
            "[ok](#real-section) [ok2](architecture/agent-design.md#8-interfaces) "
            "[bad](#nope) [bad2](architecture/agent-design.md#99-missing) [fence](#not-a-heading)"
        )
        errors: list[str] = []
        cd.check_links([doc], errors)
    finally:
        doc.unlink()
    assert errors == [
        "docs/_tmp_anchor_test.md: missing anchor -> #nope",
        "docs/_tmp_anchor_test.md: missing anchor -> architecture/agent-design.md#99-missing",
        "docs/_tmp_anchor_test.md: missing anchor -> #not-a-heading",
    ]
