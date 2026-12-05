"""Packaged copies of the design's JSON Schemas (a test keeps them identical to docs/)."""

import json
from functools import cache
from importlib.resources import files
from typing import Any


@cache
def load(name: str) -> dict[str, Any]:
    """Load ``<name>.schema.json``, for example ``load("action")``."""
    text = files(__package__).joinpath(f"{name}.schema.json").read_text(encoding="utf-8")
    schema: dict[str, Any] = json.loads(text)
    return schema
