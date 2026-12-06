"""LLM judges for what code cannot decide: visual defects (FR-22) and accepted invalid input
(FR-23). Answers must match ``findings.schema.json``; an invalid answer counts as "no finding"
and is recorded, never raised."""

import json
from collections.abc import Sequence
from dataclasses import dataclass

from jsonschema import Draft202012Validator

from bughunter_agent import schemas
from bughunter_agent.actions import extract_json
from bughunter_agent.inputs import TypedInput
from bughunter_agent.llm.base import DegenerateOutputError, LLMProvider, LLMRequest, Message
from bughunter_agent.prompts import short, template

SYSTEM = "You are a meticulous QA reviewer. You report only clear, real defects."
MAX_OUTPUT_TOKENS = 768  # room for several findings; stops a runaway answer (LLMRequest)


@dataclass(frozen=True)
class JudgedFinding:
    title: str
    description: str
    severity: str
    confidence: float


@dataclass
class JudgeStats:
    calls: int = 0
    invalid_outputs: int = 0
    discarded_low_confidence: int = 0


class Judge:
    def __init__(self, llm: LLMProvider, confidence_threshold: float = 0.6) -> None:
        self.llm = llm
        self.threshold = confidence_threshold
        self.stats = JudgeStats()
        self._schema = schemas.load("findings")
        self._validator = Draft202012Validator(self._schema)

    async def visual(self, url: str, screenshot: bytes) -> list[JudgedFinding]:
        prompt = template("visual").substitute(url=url)
        return await self._ask(prompt, (screenshot,), "visual")

    async def logic(
        self,
        *,
        url_before: str,
        url_after: str,
        status: int | None,
        inputs: Sequence[TypedInput],
        messages: Sequence[str],
        page_text: str,
    ) -> list[JudgedFinding]:
        lines = "\n".join(
            f"- {short(i.label, 60) or '(unlabelled field)'}: "
            f"'{short(i.value, 80)}' ({i.input_class})"
            for i in inputs
        )
        prompt = template("logic").substitute(
            url=url_before,
            url_after=url_after,
            status=status if status is not None else "unknown",
            inputs=lines or "(none)",
            messages=" | ".join(short(m, 120) for m in messages) or "(none)",
            page_text=short(page_text, 1500) or "(empty)",
        )
        return await self._ask(prompt, (), "logic")

    async def _ask(
        self, prompt: str, images: tuple[bytes, ...], purpose: str
    ) -> list[JudgedFinding]:
        self.stats.calls += 1
        try:
            response = await self.llm.complete(
                LLMRequest(
                    system=SYSTEM,
                    messages=(Message("user", prompt, images),),
                    json_schema=self._schema,
                    temperature=0.0,
                    purpose=purpose,
                    max_output_tokens=MAX_OUTPUT_TOKENS,
                )
            )
        except DegenerateOutputError:
            self.stats.invalid_outputs += 1  # a looping answer: no findings, like invalid JSON
            return []
        try:
            data = json.loads(extract_json(response.text))
        except json.JSONDecodeError:
            self.stats.invalid_outputs += 1
            return []
        if not self._validator.is_valid(data):
            self.stats.invalid_outputs += 1
            return []
        kept: list[JudgedFinding] = []
        for item in data["findings"]:
            if item["confidence"] < self.threshold:
                self.stats.discarded_low_confidence += 1
                continue
            kept.append(
                JudgedFinding(
                    item["title"], item["description"], item["severity"], item["confidence"]
                )
            )
        return kept
