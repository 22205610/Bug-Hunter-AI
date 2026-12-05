"""Deterministic layout defects measured in the page (FR-22, ADR 0012): broken images, text
drawn over other text, text that is cut off and text too faint to read. The checks run in
``browser/layout.js`` during Observe; this detector turns them into findings."""

from bughunter_agent.browser.observe import LayoutIssue
from bughunter_agent.detectors.base import BaseDetector, StepContext
from bughunter_agent.models import BugCategory, Finding, Severity
from bughunter_agent.prompts import path_of, short

SEVERITY = {
    "invisible-text": Severity.HIGH,  # content or a control the user cannot read
    "broken-image": Severity.MEDIUM,
    "overlap": Severity.MEDIUM,
    "clipped": Severity.LOW,
}


def title(issue: LayoutIssue) -> str:
    match issue.kind:
        case "broken-image":
            name = issue.text or path_of(str(issue.detail.get("src", ""))) or "an image"
            return f"Broken image: {short(name, 80)}"
        case "overlap":
            return f"Text overlaps other text: {short(issue.text, 90)}"
        case "clipped":
            return f"Text is cut off: '{short(issue.text, 80)}'"
        case "invisible-text":
            contrast = issue.detail.get("contrast", "?")
            return f"Text is not readable (contrast {contrast}:1): '{short(issue.text, 60)}'"
        case _:
            return f"Layout problem ({issue.kind}): {short(issue.text, 80)}"


def description(issue: LayoutIssue) -> str:
    where = f"The element {issue.selector}"
    match issue.kind:
        case "broken-image":
            return f"{where} shows no picture: {issue.detail.get('src', '')} could not be loaded."
        case "overlap":
            share = round(100 * float(issue.detail.get("overlap", 0)))
            return f"{issue.text} are drawn on top of each other ({share}% of the smaller text)."
        case "clipped":
            return (
                f"{where} needs {issue.detail.get('needed_px')} px but shows "
                f"{issue.detail.get('shown_px')} px, so part of '{issue.text}' is hidden."
            )
        case "invisible-text":
            return (
                f"{where} has a text/background contrast of {issue.detail.get('contrast')}:1, "
                "so its text is practically invisible (WCAG asks for at least 4.5:1)."
            )
        case _:
            return f"{where}: {issue.kind}."


class LayoutDetector(BaseDetector):
    name = "layout"
    category = BugCategory.VISUAL

    def __init__(self) -> None:
        self._seen: set[str] = set()

    async def on_step(self, ctx: StepContext) -> list[Finding]:
        if ctx.after is None or not ctx.after.layout:
            return []
        key = ctx.after.page_key
        if key in self._seen:
            return []  # same page in the same state: reported already
        self._seen.add(key)
        return [
            Finding(
                category=self.category,
                severity=SEVERITY.get(issue.kind, Severity.LOW),
                title=title(issue),
                description=description(issue),
                url=ctx.page_url,
                signature=f"{issue.kind}|{issue.selector}",
                detector=self.name,
                evidence={"check": issue.kind, "selector": issue.selector, **issue.detail},
            )
            for issue in ctx.after.layout
        ]
