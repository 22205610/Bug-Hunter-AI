"""Shared test helpers."""

from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs" / "architecture"


def examples(kind: str, validity: str) -> list[Path]:
    """The design's example files, e.g. ``examples("action", "valid")``."""
    return sorted((DOCS / "examples" / kind / validity).glob("*.json"))
