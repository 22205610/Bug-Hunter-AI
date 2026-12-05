"""Checks for the Phase 2 design artefacts (docs/architecture).

* OpenAPI: valid OpenAPI 3.1 (including the external JSON Schema $refs); every operation has a
  unique operationId, a tag and `x-requirements` naming existing SRS requirements; every
  API-facing functional requirement is implemented by at least one operation.
* JSON Schemas: each schema is a valid JSON Schema 2020-12 document; every example under
  examples/<schema>/valid is accepted and every example under examples/<schema>/invalid is
  rejected (with format checks for uuid, date-time and uri enabled).
* Data model: every entity in the ERD has a data-dictionary section and vice versa.

Usage: ``python scripts/check_design.py`` (exit code 1 on any problem).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError
from openapi_spec_validator import validate as validate_openapi

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_docs

ROOT = Path(__file__).resolve().parent.parent
ARCH = ROOT / "docs/architecture"
OPENAPI = ARCH / "openapi.yaml"
DATA_MODEL = ARCH / "data-model.md"
HTTP_METHODS = {"get", "post", "put", "patch", "delete"}

# Functional requirements that are (partly) delivered through the REST API.
API_FACING_FRS = {f"FR-{n}" for n in [*range(1, 11), 14, 24, 27, 28, 29, 30, 31, 35]}


def check_openapi(
    spec: dict[str, Any], base_uri: str, known_reqs: set[str], errors: list[str]
) -> None:
    try:
        validate_openapi(spec, base_uri=base_uri)
    except Exception as exc:  # the validator raises several exception types
        errors.append(f"openapi.yaml is not valid OpenAPI: {str(exc).splitlines()[0]}")
        return

    seen_ids: set[str] = set()
    covered: set[str] = set()
    for path, item in spec.get("paths", {}).items():
        for method, op in item.items():
            if method not in HTTP_METHODS:
                continue
            where = f"{method.upper()} {path}"
            op_id = op.get("operationId")
            if not op_id:
                errors.append(f"{where}: missing operationId")
            elif op_id in seen_ids:
                errors.append(f"{where}: duplicate operationId {op_id}")
            else:
                seen_ids.add(op_id)
            if not op.get("tags"):
                errors.append(f"{where}: missing tags")
            reqs = op.get("x-requirements") or []
            if not reqs:
                errors.append(f"{where}: missing x-requirements")
            for req in reqs:
                if req not in known_reqs:
                    errors.append(f"{where}: x-requirements names unknown {req}")
            covered.update(reqs)

    for fr in sorted(API_FACING_FRS - covered, key=lambda r: int(r.split("-")[1])):
        errors.append(f"{fr} is API-facing but no operation lists it in x-requirements")


def check_schemas(arch: Path, errors: list[str]) -> int:
    """Validate schemas and their examples; return the number of examples checked."""
    checked = 0
    schema_files = sorted((arch / "schemas").glob("*.schema.json"))
    if not schema_files:
        errors.append("no JSON Schemas found in docs/architecture/schemas")
    for schema_path in schema_files:
        name = schema_path.name.removesuffix(".schema.json")
        try:
            schema = json.loads(schema_path.read_text())
            Draft202012Validator.check_schema(schema)
        except (json.JSONDecodeError, SchemaError) as exc:
            errors.append(f"{schema_path.name}: invalid schema: {str(exc).splitlines()[0]}")
            continue
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        for kind in ("valid", "invalid"):
            examples = sorted((arch / "examples" / name / kind).glob("*.json"))
            if not examples:
                errors.append(f"{name}: no {kind} examples")
            for ex in examples:
                checked += 1
                ok = validator.is_valid(json.loads(ex.read_text()))
                if kind == "valid" and not ok:
                    first = next(validator.iter_errors(json.loads(ex.read_text()))).message
                    errors.append(f"{name}/valid/{ex.name} is rejected: {first[:120]}")
                if kind == "invalid" and ok:
                    errors.append(f"{name}/invalid/{ex.name} is accepted but should be rejected")
    return checked


def check_data_model(text: str, errors: list[str]) -> None:
    erd = re.search(r"```mermaid\nerDiagram\n(.*?)```", text, re.S)
    if not erd:
        errors.append("data-model.md: no erDiagram found")
        return
    entities = set(re.findall(r"^\s{4}(\w+) \{", erd.group(1), re.M))
    sections = set(re.findall(r"^### (\w+)\s*$", text, re.M))
    for missing in sorted(entities - sections):
        errors.append(f"data-model.md: entity '{missing}' has no data-dictionary section")
    for extra in sorted(sections - entities):
        errors.append(f"data-model.md: dictionary section '{extra}' is not in the ERD")


def run_checks(openapi_path: Path = OPENAPI, arch: Path = ARCH) -> tuple[list[str], dict[str, int]]:
    errors: list[str] = []
    srs = check_docs.parse_srs(check_docs.SRS.read_text(), errors)
    spec = yaml.safe_load(openapi_path.read_text())
    check_openapi(spec, openapi_path.resolve().as_uri(), set(srs.fr) | set(srs.nfr), errors)
    examples = check_schemas(arch, errors)
    check_data_model((arch / "data-model.md").read_text(), errors)
    ops = sum(1 for item in spec.get("paths", {}).values() for m in item if m in HTTP_METHODS)
    return errors, {"operations": ops, "examples": examples}


def main() -> int:
    errors, stats = run_checks()
    for e in errors:
        print("ERROR:", e)
    if not errors:
        print(
            f"design OK: OpenAPI valid ({stats['operations']} operations, all traced), "
            f"{stats['examples']} schema examples behave as expected, ERD matches dictionary"
        )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
