"""Input-validation and logic problems after a form submission (FR-23).

(a) Deterministic: a 5xx response or a JS error right after submitting an edge-case input.
(b) LLM: the logic judge says clearly invalid input was accepted without an error message.

The page's own answer beats the judge's: an input counts as rejected, and is neither sent to
the judge nor blamed by it, when after the submission its field is still on the page and
either the browser marks it invalid (the browser does not submit such a form) or a visible
error-like message names the field. A small model reads "Please enter your name" as
acceptance too often to be trusted with it.
"""

import re

from bughunter_agent.browser.observe import Snapshot
from bughunter_agent.detectors.base import BaseDetector, StepContext, bounded_llm_severity
from bughunter_agent.inputs import TypedInput
from bughunter_agent.models import BugCategory, Finding, Severity
from bughunter_agent.prompts import path_of, short

CLEARLY_INVALID = {"invalid-email", "negative", "mismatch", "non-numeric", "huge-number", "empty"}
# Whether such input did harm (a script ran, a query broke) cannot be read from the page text:
# an escaped "<script>" looks the same as one that ran. Only the deterministic crash check
# reports these; the judge's opinion about them is dropped (one false positive, ADR 0020).
NOT_FOR_THE_JUDGE = {"script-like", "sql-like"}
INJECTION_CLAIM = re.compile(r"\bxss\b|cross-site|script (?:injection|execut)|injection", re.I)
ERROR_CUE = re.compile(
    r"\b(please|must|invalid|required|enter|cannot|can't|not|should|error|match|at least"
    r"|too (?:short|long|large|small|many|few)|only)\b",
    re.IGNORECASE,
)
GENERIC_WORDS = {"your", "the", "and", "for", "with", "enter", "please", "field", "address"}


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in GENERIC_WORDS}


def names_field(message: str, label: str) -> bool:
    """``message`` mentions the field ``label``: a shared word, or one word the start of the
    other (``password`` / ``passwords``)."""
    return any(
        a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))
        for a in words(label)
        for b in words(message)
    )


def rejection(inp: TypedInput, after: Snapshot) -> str | None:
    """Why the page shows that ``inp`` was rejected, or ``None`` when it does not."""
    elements = after.observation.elements
    field = next((e for e in elements if e.id == inp.element_id), None) or next(
        (e for e in elements if inp.label and e.label == inp.label and e.form_id == inp.form_id),
        None,
    )
    if field is None:
        return None  # the form is gone: accepted, or replaced by another page
    if field.invalid:
        return f"the browser blocked the submission: {field.invalid}"
    for message in after.observation.messages or []:
        if ERROR_CUE.search(message) and names_field(message, inp.label):
            return f"the page shows: {message}"
    return None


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
        after = ctx.after
        open_inputs = [i for i in edge if rejection(i, after) is None]
        if not open_inputs:
            return []  # every edge case was visibly rejected: nothing for the judge to decide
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
            blamed = next((i for i in edge if i.label and i.label.lower() in text), open_inputs[0])
            if blamed not in open_inputs:
                continue  # the judge blames a field the page visibly rejected
            if blamed.input_class in NOT_FOR_THE_JUDGE or INJECTION_CLAIM.search(text):
                continue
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
