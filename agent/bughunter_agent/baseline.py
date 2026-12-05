"""Random-click baseline for the evaluation (US-29): an ``LLMProvider`` without a model.

It reads the element list from the step prompt and picks a random element: links and
buttons are clicked, fields get a random value from the edge-case catalogue (submitted half
the time), selects get a random option; now and then it scrolls or goes back. Everything
else (detectors, guardrails, reports) is the same as for the AI agent, so a comparison shows
what the model's choices are worth. A seed makes a run reproducible."""

import json
import random
import re
from dataclasses import dataclass

from bughunter_agent.llm.base import LLMRequest, LLMResponse

TYPEABLE = {"textbox", "searchbox", "spinbutton"}
VALUES = (
    "",
    " ",
    "LONG_TEXT",
    "-1",
    "0",
    "1.5",
    "999999999",
    "abc",
    "not-an-email",
    "user@example.com",
    "it's",
    "<script>alert(1)</script>",
    "' OR '1'='1",
    "Ünïcødé 名前 🐞",
    "hello",
)
ROW = re.compile(r"^(e-[0-9a-f]{6}(?:-\d+)?) \| ([^|]+?) \| ([^|]*?)(?: \| (.*))?$")
NO_FINDINGS = json.dumps({"findings": []})


@dataclass(frozen=True)
class Row:
    id: str
    role: str
    label: str
    details: str


def rows(prompt: str) -> list[Row]:
    found = []
    for line in prompt.splitlines():
        match = ROW.match(line)
        if match:
            found.append(Row(match[1], match[2].strip(), match[3].strip(), match[4] or ""))
    return found


def options(details: str) -> list[str]:
    match = re.search(r"options=(.*?)(?: \w+=|$| required| disabled)", details)
    return [o.strip() for o in match[1].split("|") if o.strip()] if match else []


class RandomProvider:
    name = "random"

    def __init__(self, seed: int | str | None = None) -> None:
        self.rng = random.Random(seed)  # noqa: S311 (a reproducible baseline, not security)
        self.calls = 0

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        if request.purpose in {"visual", "logic"}:
            text = NO_FINDINGS  # the baseline has no judgement
        else:
            text = json.dumps(self.choose(request.messages[0].text))
        return LLMResponse(text=text, provider=self.name, latency_ms=0)

    def choose(self, prompt: str) -> dict[str, object]:
        usable = [
            r
            for r in rows(prompt)
            if "PAYMENT" not in r.details and "disabled" not in r.details.split()
        ]
        roll = self.rng.random()
        if not usable or roll < 0.05:
            return {"type": "back", "reasoning": "Random baseline: go back."}
        if roll < 0.10:
            return {"type": "scroll", "direction": "down", "reasoning": "Random baseline."}
        row = self.rng.choice(usable)
        reasoning = f"Random baseline: {row.role} '{row.label[:40]}'."
        if row.role in TYPEABLE:
            return {
                "type": "type",
                "element_id": row.id,
                "text": self.rng.choice(VALUES),
                "submit": self.rng.random() < 0.5,
                "reasoning": reasoning,
            }
        if row.role in {"combobox", "listbox"} and options(row.details):
            option = self.rng.choice(options(row.details))
            return {
                "type": "select",
                "element_id": row.id,
                "option": option,
                "reasoning": reasoning,
            }
        return {"type": "click", "element_id": row.id, "reasoning": reasoning}
