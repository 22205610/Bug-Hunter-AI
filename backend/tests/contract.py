"""The design-first contract (docs/architecture/openapi.yaml) as a response checker.

``Contract.check`` takes one real response and returns what is wrong with it: a status the
operation does not document, a content type it does not offer, a body that does not match the
JSON schema, or a required header that is missing. The test suite runs every response through
it (conftest), so each of the backend tests is also a contract test, and the operations,
statuses and bodies it produces are exactly those the frontend was promised.

OpenAPI 3.1 schemas are JSON Schema 2020-12, so ``jsonschema`` validates them directly, with the
whole document as the base for ``#/components/...`` references.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlparse

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

SPEC_PATH = Path(__file__).resolve().parents[2] / "docs" / "architecture" / "openapi.yaml"
BASE = SPEC_PATH.as_uri()  # relative references (./schemas/...) resolve next to the file
JSON_TYPES = ("application/json", "application/problem+json")
METHODS = ("get", "put", "post", "delete", "patch")


def pointer(*parts: str) -> str:
    """A JSON pointer for a URI fragment: ``/`` and ``~`` escaped, the rest percent-encoded."""
    escaped = (p.replace("~", "~0").replace("/", "~1") for p in parts)
    return "/" + "/".join(quote(p, safe="~") for p in escaped)


SCHEMA_IDS = "https://bughunter.local/schemas/"  # the $id prefix of docs/architecture/schemas


def _local_file(uri: str) -> Resource[Any]:
    """Resolve a reference to another schema file in docs/architecture, by file URI or by its
    ``$id``; never from the network."""
    if uri.startswith(SCHEMA_IDS):
        path = SPEC_PATH.parent / "schemas" / uri.removeprefix(SCHEMA_IDS)
    else:
        path = Path(unquote(urlparse(uri).path))
        if urlparse(uri).scheme != "file":
            raise ValueError(f"only local schema files are loaded, not {uri}")
    if SPEC_PATH.parent not in path.resolve().parents:
        raise ValueError(f"only schema files next to openapi.yaml are loaded, not {uri}")
    return Resource.from_contents(json.loads(path.read_text()), default_specification=DRAFT202012)


@dataclass(frozen=True)
class Operation:
    method: str
    template: str
    regex: re.Pattern[str]


@dataclass
class Contract:
    spec: dict[str, Any]
    operations: list[Operation] = field(default_factory=list)
    exercised: set[tuple[str, str, str]] = field(default_factory=set)

    def __post_init__(self) -> None:
        resource = Resource.from_contents(self.spec, default_specification=DRAFT202012)
        # ``retrieve`` is the documented way to load references; attrs hides it from mypy.
        registry: Registry[Any] = Registry(retrieve=_local_file)  # type: ignore[call-arg]
        self.registry = registry.with_resource(BASE, resource)
        for template, ops in self.spec["paths"].items():
            regex = re.compile("^" + re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(template)) + "$")
            self.operations += [Operation(m, template, regex) for m in ops if m in METHODS]
        # Literal paths before templated ones: /runs/{id}/cancel must not match /runs/{id}.
        self.operations.sort(key=lambda op: op.template.count("{"))

    @classmethod
    def load(cls, path: Path = SPEC_PATH) -> "Contract":
        return cls(yaml.safe_load(path.read_text()))

    def find(self, method: str, path: str) -> Operation | None:
        method = method.lower()
        return next(
            (o for o in self.operations if o.method == method and o.regex.match(path)), None
        )

    def documented(self) -> set[tuple[str, str, str]]:
        """Every (method, path template, status) the contract documents."""
        return {
            (op.method, op.template, status)
            for op in self.operations
            for status in self.spec["paths"][op.template][op.method]["responses"]
        }

    def _response(self, op: Operation, status: int) -> tuple[dict[str, Any], list[str]] | None:
        """The documented response for *status* and the JSON-pointer parts to it."""
        responses = self.spec["paths"][op.template][op.method]["responses"]
        for key in (str(status), f"{str(status)[0]}XX", "default"):
            if key in responses:
                self.exercised.add((op.method, op.template, key))
                response = responses[key]
                parts = ["paths", op.template, op.method, "responses", key]
                if "$ref" in response:  # "#/components/responses/NotFound"
                    parts = response["$ref"].removeprefix("#/").split("/")
                    response = self.spec
                    for part in parts:
                        response = response[part]
                return response, parts
        return None

    def check(
        self, method: str, path: str, status: int, headers: dict[str, str], body: bytes
    ) -> list[str]:
        """What is wrong with this response; ``[]`` if it keeps the contract. Paths the
        contract does not describe (test-only routes, deliberate 404s) are not checked."""
        op = self.find(method, path)
        if op is None:
            return []
        where = f"{method.upper()} {op.template} -> {status}"
        found = self._response(op, status)
        if found is None:
            return [f"{where}: status {status} is not documented"]
        response, parts = found
        problems = [
            f"{where}: header {name} is missing"
            for name, spec in (response.get("headers") or {}).items()
            if spec.get("required") and name.lower() not in headers
        ]
        content = response.get("content") or {}
        if not content:
            if body:
                problems.append(f"{where}: documented without a body, but one was sent")
            return problems
        media_type = headers.get("content-type", "").split(";")[0].strip()
        if media_type not in content:
            return [*problems, f"{where}: content type {media_type!r} not in {sorted(content)}"]
        schema = content[media_type].get("schema")
        if schema is None or media_type not in JSON_TYPES:
            return problems
        try:
            document = json.loads(body)
        except ValueError:
            return [*problems, f"{where}: the body is not JSON"]
        ref = f"{BASE}#{pointer(*parts, 'content', media_type, 'schema')}"
        validator = Draft202012Validator(
            {"$ref": ref},
            registry=self.registry,
            format_checker=Draft202012Validator.FORMAT_CHECKER,
        )
        problems += [
            f"{where}: {'/'.join(map(str, e.absolute_path)) or '(body)'}: {e.message}"
            for e in validator.iter_errors(document)
        ]
        return problems
