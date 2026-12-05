"""Where a run reports progress, and how it is told to stop (agent-design §8, ADR 0007).

The worker supplies database/Redis implementations (Phase 5); the CLI and tests use these."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from bughunter_agent.models import BugRecord, RunStatus, StepRecord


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
