"""Shared test helpers."""

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from bughunter_agent.llm.base import LLMRequest

DOCS = Path(__file__).resolve().parents[2] / "docs" / "architecture"


def examples(kind: str, validity: str) -> list[Path]:
    """The design's example files, e.g. ``examples("action", "valid")``."""
    return sorted((DOCS / "examples" / kind / validity).glob("*.json"))


Move = tuple[Any, ...]


class Tour:
    """A scripted 'LLM' that follows moves, finding element IDs by label in the step prompt.

    Moves: ("click", label), ("type", label, text, submit), ("fill", [(label, value), ...],
    submit), ("go", path), ("scroll",), ("back",), ("finish",). After the last move it scrolls
    (``then="scroll"``) or finishes."""

    def __init__(self, moves: list[Move], then: str = "finish") -> None:
        self.moves = list(moves)
        self.then = then

    def __call__(self, request: LLMRequest) -> str:
        prompt = request.messages[-1].text
        move = self.moves.pop(0) if self.moves else (self.then,)
        kind, *args = move
        action: dict[str, Any] = {"type": kind, "reasoning": f"Tour step: {move}."}
        if kind == "click":
            action["element_id"] = element_id(prompt, args[0])
        elif kind == "type":
            action |= {"element_id": element_id(prompt, args[0]), "text": args[1]}
            action["submit"] = args[2]
        elif kind == "fill":
            action["fields"] = [
                {"element_id": element_id(prompt, label), "value": value}
                for label, value in args[0]
            ]
            action["submit"] = args[1]
        elif kind == "go":
            action = {"type": "navigate", "url": urljoin(current_url(prompt), args[0])}
            action["reasoning"] = "Tour step."
        elif kind == "scroll":
            action["direction"] = "down"
        return json.dumps(action)


def current_url(prompt: str) -> str:
    return next(line for line in prompt.splitlines() if line.startswith("Current page: "))[14:]


def element_id(prompt: str, label: str) -> str:
    rows = [line.split(" | ") for line in prompt.splitlines() if line.startswith("e-")]
    for match in (lambda text: text == label, lambda text: label in text):
        for row in rows:
            if len(row) > 2 and match(row[2]):
                return row[0]
    raise AssertionError(f"no element labelled {label!r} in:\n{prompt}")


async def eventually(check: Callable[[], bool], timeout_s: float = 10.0) -> None:
    """Wait until ``check()`` is true: browser events arrive asynchronously, later under load."""
    deadline = time.monotonic() + timeout_s
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError(f"condition not met within {timeout_s} s")
        await asyncio.sleep(0.05)


TRUTH = Path(__file__).resolve().parents[2] / "demo-site" / "planted_bugs.json"
