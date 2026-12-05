"""Detector interface and the context a detector sees (agent-design §8, §9)."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from bughunter_agent.browser.observe import Snapshot
from bughunter_agent.browser.session import Evidence
from bughunter_agent.inputs import TypedInput
from bughunter_agent.judge import Judge
from bughunter_agent.models import (
    Action,
    BugCategory,
    Element,
    Finding,
    Severity,
    StepOutcome,
)


@dataclass(frozen=True)
class DetectorConfig:
    slow_page_threshold_ms: int = 3_000
    visual_confidence_threshold: float = 0.6
    broken_link_limit: int = 100
    broken_link_timeout_s: float = 5.0


@dataclass
class StepContext:
    step: int
    base_url: str
    action: Action | None
    target: Element | None
    outcome: StepOutcome
    before: Snapshot
    after: Snapshot | None
    evidence: Evidence
    config: DetectorConfig
    judge: Judge | None = None
    visual_judge: bool = True  # which LLM judges this run uses (RunConfig decides)
    logic_judge: bool = True
    submitted_inputs: Sequence[TypedInput] = ()  # inputs in the form this action submitted
    page_text: str = ""  # visible text after the action, for the logic judge
    judges_allowed: bool = True  # False when the run is short of time (agent-design §10)

    @property
    def page_url(self) -> str:
        return self.after.observation.url if self.after else self.before.observation.url


@dataclass
class RunContext:
    base_url: str
    config: DetectorConfig
    links: dict[str, str] = field(default_factory=dict)  # link URL -> first page it was seen on
    statuses: dict[str, int] = field(default_factory=dict)  # URL -> HTTP status seen in the run


class Detector(Protocol):
    name: str
    category: BugCategory

    async def on_step(self, ctx: StepContext) -> list[Finding]: ...

    async def on_run_end(self, ctx: RunContext) -> list[Finding]: ...


class BaseDetector:
    """Defaults: nothing to report."""

    name = "base"
    category = BugCategory.CONSOLE

    async def on_step(self, ctx: StepContext) -> list[Finding]:
        return []

    async def on_run_end(self, ctx: RunContext) -> list[Finding]:
        return []


SEVERITY_FROM_LLM = {
    "critical": Severity.HIGH,
    "high": Severity.HIGH,
    "medium": Severity.MEDIUM,
    "low": Severity.LOW,
}


def bounded_llm_severity(proposed: str, minimum: Severity = Severity.LOW) -> Severity:
    """FR-26: the LLM proposes, the rules bound it - never critical, never below ``minimum``."""
    severity = SEVERITY_FROM_LLM.get(proposed, Severity.MEDIUM)
    return severity if severity.rank >= minimum.rank else minimum
