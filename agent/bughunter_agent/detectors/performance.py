"""Slow page loads and navigation timeouts (FR-21)."""

from urllib.parse import urljoin

from bughunter_agent.detectors.base import BaseDetector, StepContext
from bughunter_agent.models import BugCategory, Finding, NavigateAction, Severity
from bughunter_agent.prompts import path_of


def requested_url(ctx: StepContext) -> str:
    """The page the action tried to open: after a timeout the browser is still on the old one."""
    before = ctx.before.observation.url
    if isinstance(ctx.action, NavigateAction):
        return urljoin(before, ctx.action.url)
    if ctx.target is not None and ctx.target.href:
        return urljoin(before, ctx.target.href)
    return ctx.page_url


class PerformanceDetector(BaseDetector):
    name = "performance"
    category = BugCategory.PERFORMANCE

    async def on_step(self, ctx: StepContext) -> list[Finding]:
        evidence = ctx.evidence
        threshold = ctx.config.slow_page_threshold_ms
        if evidence.navigation_timeout:
            url = requested_url(ctx)
            return [
                Finding(
                    category=self.category,
                    severity=Severity.HIGH,
                    title=f"Page load timed out: {path_of(url)}",
                    description=f"{url} did not finish loading within the navigation timeout.",
                    url=url,
                    signature="timeout",
                    detector=self.name,
                    evidence={"timeout": True},
                )
            ]
        load = evidence.load_ms
        if load is None or load <= threshold:
            return []
        severity = Severity.MEDIUM if load > 2 * threshold else Severity.LOW
        return [
            Finding(
                category=self.category,
                severity=severity,
                title=f"Slow page: {path_of(ctx.page_url)} took {load / 1000:.1f} s to load",
                description=(
                    f"The load event of {ctx.page_url} fired after {load / 1000:.1f} s "
                    f"(threshold {threshold / 1000:g} s)."
                ),
                url=ctx.page_url,
                signature="slow",
                detector=self.name,
                evidence={"load_ms": round(load), "threshold_ms": threshold},
            )
        ]
