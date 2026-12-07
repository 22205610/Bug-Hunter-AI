"""Classify typed inputs (agent-design §6), so the validation detector knows which submissions
used edge cases and can name the field and input class in its signature."""

import re
from dataclasses import dataclass

from bughunter_agent.models import Element

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
NUMBER = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")
CONFIRM_LABEL = re.compile(r"confirm|repeat|again|re-?enter|verify", re.I)
NUMERIC_HINT = re.compile(r"\b(?:quantity|qty|amount|age|price|number|count)\b", re.I)
EMAIL_HINT = re.compile(r"e-?mail", re.I)

VALID = "valid"


@dataclass(frozen=True)
class TypedInput:
    element_id: str
    label: str
    value: str
    input_class: str
    form_id: str | None
    input_type: str | None

    @property
    def is_edge_case(self) -> bool:
        return self.input_class != VALID


def classify(value: str, element: Element, earlier: list[TypedInput] | None = None) -> str:
    """The input class: ``valid`` or the kind of edge case, e.g. ``negative``, ``invalid-email``."""
    label = element.label or ""
    kind = (element.type or "").lower()
    if value == "":
        return "empty"
    if not value.strip():
        return "whitespace"
    if kind == "password" and CONFIRM_LABEL.search(label):
        previous = [
            i for i in earlier or [] if i.input_type == "password" and i.form_id == element.form_id
        ]
        if previous and previous[-1].value != value:
            return "mismatch"
    if len(value) >= 1000:
        return "long"
    if re.search(r"<\s*script|javascript:", value, re.I):
        return "script-like"
    if re.search(r"'\s*(or|and)\s*'|--|;\s*drop\s", value, re.I):
        return "sql-like"
    if kind == "email" or EMAIL_HINT.search(label):
        return VALID if EMAIL.match(value.strip()) else "invalid-email"
    if kind == "number" or element.role == "spinbutton" or NUMERIC_HINT.search(label):
        return _number_class(value.strip())
    if "'" in value or '"' in value:
        return "quote"
    if any(ord(ch) > 127 for ch in value):
        return "unicode"
    return VALID


def _number_class(value: str) -> str:
    if not NUMBER.match(value):
        return "non-numeric"
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")) or abs(number) >= 1e9:
        return "huge-number"
    if number < 0:
        return "negative"
    if number == 0:
        return "zero"
    if not number.is_integer():
        return "decimal"
    return VALID
