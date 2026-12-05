"""JavaScript errors and uncaught exceptions (FR-19)."""

from urllib.parse import urlparse

from bughunter_agent.actions import same_origin
from bughunter_agent.bugs import normalise_message
from bughunter_agent.detectors.base import BaseDetector, StepContext
from bughunter_agent.models import BugCategory, Finding, Severity
from bughunter_agent.prompts import short

# Chrome logs every failed request as a console error; those are network bugs, not console bugs.
NETWORK_NOISE = ("Failed to load resource",)


class ConsoleErrorDetector(BaseDetector):
    name = "console-error"
    category = BugCategory.CONSOLE

    async def on_step(self, ctx: StepContext) -> list[Finding]:
        findings: list[Finding] = []
        for error in ctx.evidence.page_errors:
            findings.append(
                Finding(
                    category=self.category,
                    severity=Severity.HIGH,
                    title=f"Uncaught error: {short(error, 100)}",
                    description=f"An uncaught JavaScript exception was thrown: {error}",
                    url=ctx.page_url,
                    signature=normalise_message(error),
                    detector=self.name,
                    evidence={"message": error},
                )
            )
        for entry in ctx.evidence.console:
            if entry.type != "error" or entry.text.startswith(NETWORK_NOISE):
                continue
            if entry.url and not same_origin(entry.url, ctx.base_url):
                continue  # third-party script noise
            source = urlparse(entry.url).path.rsplit("/", 1)[-1] if entry.url else ""
            findings.append(
                Finding(
                    category=self.category,
                    severity=Severity.MEDIUM,
                    title=f"Console error: {short(entry.text, 100)}",
                    description=f"The page logged an error to the console: {entry.text}",
                    url=ctx.page_url,
                    signature=f"{normalise_message(entry.text)}|{source}",
                    detector=self.name,
                    evidence={"message": entry.text, "source": entry.url},
                )
            )
        return findings
