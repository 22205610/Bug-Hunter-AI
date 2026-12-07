"""Turn raw LLM text into a validated action (agent-design §5, ADR 0004).

Pipeline: extract JSON (tolerating Markdown fences and chatter) -> ``json.loads`` -> JSON Schema
validation -> semantic checks against the current observation. Every failure becomes a short,
specific message that the repair prompt sends back to the LLM.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError
from pydantic import TypeAdapter

from bughunter_agent import schemas
from bughunter_agent.models import (
    Action,
    ClickAction,
    Element,
    FillAction,
    NavigateAction,
    Observation,
    SelectAction,
    TypeAction,
)

ACTION_ADAPTER: TypeAdapter[Action] = TypeAdapter(Action)
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.I)
_VARIANT_REQUIRED = {
    "click": ["element_id"],
    "type": ["element_id", "text"],
    "select": ["element_id", "option"],
    "fill": ["fields"],
    "navigate": ["url"],
    "scroll": ["direction"],
}


@dataclass
class ParseResult:
    action: Action | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.action is not None


def decoding_schema() -> dict[str, Any]:
    """A flat superset of the action schema for constrained decoding (Ollama ``format``).

    Small models given the strict ``oneOf`` schema as a decoding grammar produce broken output
    (measured with gemma3:4b). This flat schema - every field of every variant, only ``type`` and
    ``reasoning`` required - decodes reliably; the strict schema is still enforced afterwards.
    Property order matters for the grammar: the model writes its reasoning first, then the
    action type, then the fields that type needs.
    """
    strict = schemas.load("action")
    top = strict["properties"]
    properties: dict[str, Any] = {"reasoning": top["reasoning"], "type": top["type"]}
    for branch in strict["oneOf"]:
        for name, spec in branch["properties"].items():
            if name in properties or name in top or spec is True:
                continue
            properties[name] = _without_refs(spec)
    properties["test_intent"] = top["test_intent"]
    return {"type": "object", "properties": properties, "required": ["reasoning", "type"]}


def _without_refs(spec: Any) -> Any:
    """The spec with every ``$ref`` (only to string definitions here) as a plain string: the
    flat schema has no ``$defs``, and decoding grammars do not follow references."""
    if isinstance(spec, dict):
        if "$ref" in spec:
            return {"type": "string"}
        return {key: _without_refs(value) for key, value in spec.items()}
    if isinstance(spec, list):
        return [_without_refs(value) for value in spec]
    return spec


def extract_json(text: str) -> str:
    """Return the JSON object in ``text``: inside a code fence, or from the first ``{`` to the
    matching ``}``. Returns the stripped text unchanged when no object is found."""
    fenced = _FENCE.search(text)
    candidate = fenced.group(1) if fenced else text
    start = candidate.find("{")
    if start < 0:
        return candidate.strip()
    depth, in_string, escaped = 0, False, False
    for i in range(start, len(candidate)):
        ch = candidate[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return candidate[start : i + 1]
    return candidate[start:].strip()


def _schema_errors(data: object) -> list[str]:
    """Readable schema errors. ``oneOf`` errors are reported for the variant named by ``type``."""
    validator = Draft202012Validator(schemas.load("action"))
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.path))
    if not errors:
        return []
    if not isinstance(data, dict):
        return ["the reply must be one JSON object, not " + type(data).__name__]
    messages: list[str] = []
    action_type = data.get("type")
    for error in errors:
        if error.validator == "oneOf" and action_type in _VARIANT_REQUIRED:
            missing = [f for f in _VARIANT_REQUIRED[str(action_type)] if f not in data]
            extra = _extra_fields(error)
            if missing:
                messages.append(f"'{action_type}' needs field(s): {', '.join(missing)}")
            if extra:
                messages.append(f"'{action_type}' does not allow field(s): {', '.join(extra)}")
            messages.extend(_variant_value_errors(error, str(action_type)))
        elif error.validator != "oneOf":
            where = ".".join(str(p) for p in error.path) or "reply"
            messages.append(f"{where}: {error.message}")
    return list(dict.fromkeys(messages)) or ["the reply does not match any action type"]


def _extra_fields(error: ValidationError) -> list[str]:
    extra: list[str] = []
    for sub in error.context or []:
        if sub.validator == "additionalProperties":
            extra.extend(re.findall(r"'([^']+)' was unexpected", sub.message))
    return sorted(set(extra))


def _variant_value_errors(error: ValidationError, action_type: str) -> list[str]:
    """Value errors (pattern, length, enum) from the branch whose ``type`` matched."""
    out: list[str] = []
    for sub in error.context or []:
        branch = error.schema["oneOf"][sub.relative_schema_path[0]]  # type: ignore[index]
        if branch["properties"]["type"].get("const") != action_type:
            continue
        if sub.validator in {"pattern", "maxLength", "minLength", "enum", "type"}:
            where = ".".join(str(p) for p in sub.path)
            out.append(f"{where}: {sub.message}")
    return out


def semantic_errors(action: Action, observation: Observation, base_url: str) -> list[str]:
    errors: list[str] = []
    if isinstance(action, ClickAction | TypeAction | SelectAction):
        element = observation.element(action.element_id)
        if element is None:
            return [f"element_id {action.element_id} is not in the current observation"]
        if element.disabled:
            errors.append(f"element {action.element_id} ('{element.label}') is disabled")
        if isinstance(action, SelectAction) and action.option not in (element.options or []):
            errors.append(
                f"option '{action.option}' is not one of {element.options or []} "
                f"for {action.element_id}"
            )
        is_text_field = element.tag in {"input", "textarea"} or element.role == "textbox"
        if isinstance(action, TypeAction) and not is_text_field:
            errors.append(f"element {action.element_id} ('{element.label}') is not a text field")
    if isinstance(action, FillAction):
        errors += fill_errors(action, observation)
    if isinstance(action, NavigateAction) and not same_origin(
        urljoin(observation.url, action.url), base_url
    ):
        errors.append(f"url {action.url} is outside {origin_of(base_url)}")
    return errors


CHECKABLE = {"checkbox", "radio"}
TRUE_FALSE = {"true", "false"}


def is_checkable(element: Element) -> bool:
    return (element.type or "").lower() in CHECKABLE or element.role in CHECKABLE


def fill_errors(action: FillAction, observation: Observation) -> list[str]:
    """Every field exists, is enabled and takes the value given; all are in one form; that
    form can be submitted when asked to (ADR 0020)."""
    errors: list[str] = []
    forms: set[str | None] = set()
    seen: set[str] = set()
    for item in action.fields:
        element = observation.element(item.element_id)
        if element is None:
            errors.append(f"element_id {item.element_id} is not in the current observation")
            continue
        if item.element_id in seen:
            errors.append(f"element {item.element_id} appears twice in 'fields'")
        seen.add(item.element_id)
        forms.add(element.form_id)
        if element.disabled:
            errors.append(f"element {item.element_id} ('{element.label}') is disabled")
        elif element.options:
            if item.value not in element.options:
                errors.append(
                    f"'{item.value}' is not one of {element.options} for {item.element_id}"
                )
        elif is_checkable(element):
            if item.value.lower() not in TRUE_FALSE:
                errors.append(
                    f'{item.element_id} is a {element.type or element.role}: use "true" or "false"'
                )
        elif not (element.tag in {"input", "textarea"} or element.role == "textbox"):
            errors.append(f"element {item.element_id} ('{element.label}') is not a form field")
    if len(forms) > 1:
        errors.append("all fields of one 'fill' must belong to the same form")
    elif action.submit and forms == {None}:
        errors.append(
            "these fields are not in a form, so 'fill' cannot submit them; "
            'use "submit": false, then click the button'
        )
    return errors


def parse_action(text: str, observation: Observation, base_url: str) -> ParseResult:
    raw = extract_json(text)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return ParseResult(errors=[f"the reply is not valid JSON ({exc.msg} at char {exc.pos})"])
    errors = _schema_errors(data)
    if errors:
        return ParseResult(errors=errors)
    action = ACTION_ADAPTER.validate_python(data)
    errors = semantic_errors(action, observation, base_url)
    return ParseResult(action=None if errors else action, errors=errors)


def origin_of(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}".lower()


def same_origin(url: str, base_url: str) -> bool:
    return origin_of(url) == origin_of(base_url)
