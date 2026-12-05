"""Input-validation and logic problems after a form submission (FR-23).

(a) Deterministic: a 5xx response or a JS error right after submitting an edge-case input.
(b) LLM: the logic judge says clearly invalid input was accepted without an error message.
"""

from bughunter_agent.detectors.base import BaseDetector, StepContext, bounded_llm_severity
from bughunter_agent.inputs import TypedInput
from bughunter_agent.models import BugCategory, Finding, Severity
from bughunter_agent.prompts import path_of, short

CLEARLY_INVALID = {"invalid-email", "negative", "mismatch", "non-numeric", "huge-number", "empty"}


def _signature(inp: TypedInput) -> str:
    return f"{inp.label.lower()}|{inp.input_class}"


class ValidationDetector(BaseDetector):
    name = "validation"
    category = BugCategory.VALIDATION

    async def on_step(self, ctx: StepContext) -> list[Finding]:
        edge = [i for i in ctx.submitted_inputs if i.is_edge_case]
        if not edge:
            return []
        crash = self._crash(ctx, edge)
        if crash:
            return crash
        if ctx.judge is None or not ctx.logic_judge or not ctx.judges_allowed or not ctx.after:
            return []
        status = next(
            (r.status for r in reversed(ctx.evidence.responses) if r.resource_type == "document"),
            None,
        )
        judged = await ctx.judge.logic(
            url_before=ctx.before.observation.url,
            url_after=ctx.page_url,
            status=status,
            inputs=ctx.submitted_inputs,
            messages=ctx.after.observation.messages or [],
            page_text=ctx.page_text,
        )
        findings = []
        for j in judged:
            text = f"{j.title} {j.description}".lower()
            blamed = next((i for i in edge if i.label and i.label.lower() in text), edge[0])
            minimum = Severity.MEDIUM if blamed.input_class in CLEARLY_INVALID else Severity.LOW
            findings.append(
                Finding(
                    category=self.category,
                    severity=bounded_llm_severity(j.severity, minimum),
                    title=j.title,
                    description=j.description,
                    url=ctx.page_url,
                    location=ctx.before.observation.url,
                    signature=_signature(blamed),
                    detector=self.name,
                    confidence=j.confidence,
                    evidence={
                        "input": blamed.value[:200],
                        "field": blamed.label,
                        "input_class": blamed.input_class,
                    },
                )
            )
        return findings

    def _crash(self, ctx: StepContext, edge: list[TypedInput]) -> list[Finding]:
        server_errors = [
            r
            for r in ctx.evidence.responses
            if r.status >= 500 and r.resource_type in {"document", "xhr", "fetch"}
        ]
        if not server_errors and not ctx.evidence.page_errors:
            return []
        inp = edge[0]
        what = (
            f"HTTP {server_errors[0].status} from {server_errors[0].method} "
            f"{path_of(server_errors[0].url)}"
            if server_errors
            else f"a JavaScript error ({short(ctx.evidence.page_errors[0], 80)})"
        )
        evidence: dict[str, object] = {
            "input": inp.value[:200],
            "field": inp.label,
            "input_class": inp.input_class,
        }
        if server_errors:
            evidence["request_url"] = server_errors[0].url
            evidence["status"] = server_errors[0].status
        return [
            Finding(
                category=self.category,
                severity=Severity.HIGH,
                title=(
                    f"Submitting {inp.input_class} input in '{short(inp.label, 40)}' "
                    f"causes {what.split(' (')[0]}"
                ),
                description=(
                    f"After submitting '{short(inp.value, 80)}' ({inp.input_class}) in the field "
                    f"'{inp.label}', the application failed with {what} instead of showing "
                    "a validation message."
                ),
                url=ctx.page_url,
                location=ctx.before.observation.url,
                signature=_signature(inp),
                detector=self.name,
                evidence=evidence,
            )
        ]
