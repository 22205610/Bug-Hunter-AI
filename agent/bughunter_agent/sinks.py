"""Where a run reports progress, and how it is told to stop (agent-design §8, ADR 0007).

The worker supplies database/Redis implementations (Phase 5); the CLI and tests use these."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from bughunter_agent.credentials import Redactor, redact_tree
from bughunter_agent.models import Action, BugRecord, RunStatus, StepRecord


class EventSink(Protocol):
    async def step_completed(self, step: StepRecord) -> None: ...
    async def bug_found(self, bug: BugRecord, is_new: bool) -> None: ...
    async def run_status(self, status: RunStatus, message: str | None = None) -> None: ...


class CancelToken(Protocol):
    async def is_cancelled(self) -> bool: ...


@dataclass
class MemorySink:
    """Keeps every event; optionally prints a one-line log (CLI)."""

    log: Callable[[str], None] | None = None
    steps: list[StepRecord] = field(default_factory=list)
    bugs: list[tuple[BugRecord, bool]] = field(default_factory=list)
    statuses: list[tuple[RunStatus, str | None]] = field(default_factory=list)

    async def step_completed(self, step: StepRecord) -> None:
        self.steps.append(step)
        if self.log:
            from bughunter_agent.prompts import describe_action, path_of

            note = f" ({step.error})" if step.error else ""
            self.log(
                f"step {step.index:>2} {step.outcome.value:<7} "
                f"{describe_action(step.action, step.target_label)}"
                f" -> {path_of(step.url_after)}{note}"
            )

    async def bug_found(self, bug: BugRecord, is_new: bool) -> None:
        self.bugs.append((bug, is_new))
        if self.log and is_new:
            self.log(f"   BUG [{bug.severity.value}/{bug.category.value}] {bug.title}")

    async def run_status(self, status: RunStatus, message: str | None = None) -> None:
        self.statuses.append((status, message))
        if self.log:
            self.log(f"run {status.value}" + (f": {message}" if message else ""))


class RedactingSink:
    """Passes events on with saved login values replaced by their placeholders (ADR 0017), so
    no stored step, bug or status holds them, whatever a page echoed back."""

    def __init__(self, inner: EventSink, redact: Redactor) -> None:
        self.inner = inner
        self.redact = redact

    def _strings(self, model: Any) -> dict[str, object]:
        return {k: self.redact(v) for k, v in model if isinstance(v, str)}

    def action(self, action: Action | None) -> Action | None:
        return action.model_copy(update=self._strings(action)) if action else None

    def step(self, step: StepRecord) -> StepRecord:
        return step.model_copy(update={**self._strings(step), "action": self.action(step.action)})

    def bug(self, bug: BugRecord) -> BugRecord:
        return bug.model_copy(
            update={
                **self._strings(bug),
                "evidence": redact_tree(bug.evidence, self.redact),
                "reproduction_steps": [self.redact(s) for s in bug.reproduction_steps],
            }
        )

    async def step_completed(self, step: StepRecord) -> None:
        await self.inner.step_completed(self.step(step))

    async def bug_found(self, bug: BugRecord, is_new: bool) -> None:
        await self.inner.bug_found(self.bug(bug), is_new)

    async def run_status(self, status: RunStatus, message: str | None = None) -> None:
        await self.inner.run_status(status, self.redact(message) if message else message)


class NeverCancel:
    async def is_cancelled(self) -> bool:
        return False


class EventCancel:
    """Cancelled once ``cancel()`` is called (e.g. from a signal handler)."""

    def __init__(self) -> None:
        self._event = asyncio.Event()

    def cancel(self) -> None:
        self._event.set()

    async def is_cancelled(self) -> bool:
        return self._event.is_set()


class CancelAfterSteps:
    """Test helper: cancelled after ``n`` checks."""

    def __init__(self, n: int) -> None:
        self.remaining = n

    async def is_cancelled(self) -> bool:
        self.remaining -= 1
        return self.remaining < 0
