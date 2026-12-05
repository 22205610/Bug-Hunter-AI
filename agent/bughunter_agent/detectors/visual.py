"""Visual defects judged by a vision LLM on new page states (FR-22). Opt-in (ADR 0012): the
deterministic LayoutDetector covers the common defects; a small local model reports many
false positives."""

from bughunter_agent.bugs import title_signature
from bughunter_agent.detectors.base import BaseDetector, StepContext, bounded_llm_severity
from bughunter_agent.models import BugCategory, Finding


class VisualDetector(BaseDetector):
    name = "visual-judge"
    category = BugCategory.VISUAL

    def __init__(self) -> None:
        self._seen: set[str] = set()

    async def on_step(self, ctx: StepContext) -> list[Finding]:
        if ctx.after is None or ctx.judge is None or not ctx.visual_judge:
            return []
        if not ctx.judges_allowed:
            return []
        key = ctx.after.page_key
        if key in self._seen:
            return []  # same page in the same state: judged already
        self._seen.add(key)
        judged = await ctx.judge.visual(ctx.page_url, ctx.after.screenshot)
        return [
            Finding(
                category=self.category,
                severity=bounded_llm_severity(j.severity),
                title=j.title,
                description=j.description,
                url=ctx.page_url,
                signature=title_signature(j.title),
                detector=self.name,
                confidence=j.confidence,
                evidence={"judge": "visual"},
            )
            for j in judged
        ]
