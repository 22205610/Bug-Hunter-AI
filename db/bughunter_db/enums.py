"""Enumerated column types. Values match the API contract (docs/architecture/openapi.yaml)."""

from enum import StrEnum


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class StepOutcome(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"


class BugCategory(StrEnum):
    CONSOLE = "console"
    NETWORK = "network"
    PERFORMANCE = "performance"
    VISUAL = "visual"
    VALIDATION = "validation"


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class TriageStatus(StrEnum):
    UNTRIAGED = "untriaged"
    CONFIRMED = "confirmed"
    FALSE_POSITIVE = "false_positive"


FINISHED_STATUSES = frozenset(
    {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.TIMED_OUT}
)
