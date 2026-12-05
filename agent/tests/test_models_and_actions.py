"""Models agree with the design's JSON Schemas; LLM replies are parsed and checked (ADR 0004)."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from bughunter_agent import schemas
from bughunter_agent.actions import ACTION_ADAPTER, extract_json, parse_action, same_origin
from bughunter_agent.models import (
    ClickAction,
    Element,
    NavigateAction,
    Observation,
    Severity,
    TypeAction,
    Viewport,
)

DOCS = Path(__file__).resolve().parents[2] / "docs" / "architecture"
BASE = "http://shop.test"


@pytest.mark.parametrize("name", ["action", "findings", "observation"])
def test_packaged_schema_is_identical_to_design(name: str) -> None:
    design = json.loads((DOCS / "schemas" / f"{name}.schema.json").read_text())
    assert schemas.load(name) == design


def examples(kind: str, validity: str) -> list[Path]:
    return sorted((DOCS / "examples" / kind / validity).glob("*.json"))


@pytest.mark.parametrize("path", examples("action", "valid"), ids=lambda p: p.stem)
def test_model_accepts_valid_action_examples(path: Path) -> None:
    ACTION_ADAPTER.validate_python(json.loads(path.read_text()))


@pytest.mark.parametrize("path", examples("action", "invalid"), ids=lambda p: p.stem)
def test_model_rejects_invalid_action_examples(path: Path) -> None:
    data = json.loads(path.read_text())
    with pytest.raises(ValidationError):
        ACTION_ADAPTER.validate_python(data)


@pytest.mark.parametrize("path", examples("observation", "valid"), ids=lambda p: p.stem)
def test_model_accepts_valid_observation_examples(path: Path) -> None:
    Observation.model_validate(json.loads(path.read_text()))


def test_model_output_matches_the_schema() -> None:
    """What the agent sends (observations) and accepts (actions) is valid under the contract."""
    obs = observation()
    Draft202012Validator(schemas.load("observation")).validate(obs.model_dump(exclude_none=True))
    action = TypeAction(element_id="e-0b9d4e", text="-1", submit=True, reasoning="boundary")
    Draft202012Validator(schemas.load("action")).validate(action.model_dump(exclude_none=True))


def test_severity_rank() -> None:
    assert [s.rank for s in Severity] == [3, 2, 1, 0]


# --------------------------------------------------------------------------- parsing


def observation(url: str = BASE + "/cart") -> Observation:
    return Observation(
        step=1,
        url=url,
        title="Cart",
        viewport=Viewport(width=1280, height=800, scroll_y=0, page_height=1600),
        elements=[
            Element(id="e-0b9d4e", role="spinbutton", tag="input", type="number", label="Quantity"),
            Element(id="e-11aa22", role="button", tag="button", label="Update cart"),
            Element(id="e-33bb44", role="button", tag="button", label="Old", disabled=True),
            Element(id="e-55cc66", role="combobox", tag="select", label="Size", options=["S", "M"]),
        ],
    )


@pytest.mark.parametrize(
    "text",
    [
        '{"type": "click", "element_id": "e-11aa22", "reasoning": "update"}',
        '```json\n{"type": "click", "element_id": "e-11aa22", "reasoning": "update"}\n```',
        'Sure! Here it is: {"type": "click", "element_id": "e-11aa22", "reasoning": "a } b"} ok',
    ],
)
def test_parse_valid_reply(text: str) -> None:
    result = parse_action(text, observation(), BASE)
    assert result.errors == []
    assert isinstance(result.action, ClickAction)


def test_extract_json_without_object() -> None:
    assert extract_json("  no json here ") == "no json here"
    assert extract_json('{"a": "unterminated') == '{"a": "unterminated'
    assert extract_json('{"a": "x\\"}y"} tail') == '{"a": "x\\"}y"}'


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("I will click the button", "not valid JSON"),
        ("[1, 2]", "one JSON object, not list"),
        ('{"type": "click", "reasoning": "x"}', "'click' needs field(s): element_id"),
        ('{"type": "type", "element_id": "e-0b9d4e", "reasoning": "x"}', "needs field(s): text"),
        (
            '{"type": "click", "element_id": "e-11aa22", "reasoning": "x", "why": 1}',
            "'click' does not allow field(s): why",
        ),
        (
            '{"type": "click", "element_id": "button-3", "reasoning": "x"}',
            "element_id: 'button-3' does not match",
        ),
        ('{"type": "jump", "reasoning": "x"}', "type: 'jump' is not one of"),
        ('{"type": "back"}', "'reasoning' is a required property"),
        (
            '{"type": "scroll", "direction": "left", "reasoning": "x"}',
            "direction: 'left' is not one of",
        ),
        (
            '{"type": "click", "element_id": "e-999999", "reasoning": "x"}',
            "e-999999 is not in the current observation",
        ),
        ('{"type": "click", "element_id": "e-33bb44", "reasoning": "x"}', "('Old') is disabled"),
        (
            '{"type": "select", "element_id": "e-55cc66", "option": "XL", "reasoning": "x"}',
            "option 'XL' is not one of ['S', 'M']",
        ),
        (
            '{"type": "type", "element_id": "e-11aa22", "text": "a", "reasoning": "x"}',
            "('Update cart') is not a text field",
        ),
        (
            '{"type": "navigate", "url": "https://evil.test/", "reasoning": "x"}',
            "is outside http://shop.test",
        ),
    ],
)
def test_parse_reports_specific_errors(text: str, error: str) -> None:
    result = parse_action(text, observation(), BASE)
    assert result.action is None
    assert any(error in e for e in result.errors), result.errors


def test_relative_navigation_is_same_origin() -> None:
    result = parse_action(
        '{"type": "navigate", "url": "/deals", "reasoning": "x"}', observation(), BASE
    )
    assert isinstance(result.action, NavigateAction)


@pytest.mark.parametrize(
    ("url", "same"),
    [
        ("http://shop.test/a", True),
        ("HTTP://SHOP.TEST/a", True),
        ("https://shop.test/a", False),
        ("http://shop.test:8080/a", False),
        ("http://evil.test/?u=http://shop.test", False),
    ],
)
def test_same_origin(url: str, same: bool) -> None:
    assert same_origin(url, BASE) is same
