"""Core data models. The JSON Schemas in ``schemas/`` are the contract (ADR 0004); these Pydantic
models mirror them for typed use, and a test checks both accept and reject the same examples."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

ELEMENT_ID_PATTERN = r"^e-[0-9a-f]{6}(-[0-9]+)?$"
ElementId = Annotated[str, Field(pattern=ELEMENT_ID_PATTERN)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --------------------------------------------------------------------------- enums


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

    @property
    def rank(self) -> int:
        return ["low", "medium", "high", "critical"].index(self.value)


class StepOutcome(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    BLOCKED = "blocked"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    FAILED = "failed"


TestIntent = Literal[
    "explore",
    "happy-path",
    "boundary",
    "invalid-format",
    "empty",
    "long-input",
    "special-chars",
    "injection-like",
    "navigation",
]

# --------------------------------------------------------------------------- actions


class _Action(Strict):
    reasoning: str = Field(min_length=1, max_length=500)
    test_intent: TestIntent | None = None


class ClickAction(_Action):
    type: Literal["click"] = "click"
    element_id: ElementId


class TypeAction(_Action):
    type: Literal["type"] = "type"
    element_id: ElementId
    text: str = Field(max_length=10_000)
    submit: bool = False


class SelectAction(_Action):
    type: Literal["select"] = "select"
    element_id: ElementId
    option: str = Field(min_length=1, max_length=500)


class FieldValue(Strict):
    element_id: ElementId
    value: str = Field(max_length=10_000)


class FillAction(_Action):
    """Several fields of one form in one step, then (usually) submit it (ADR 0020)."""

    type: Literal["fill"] = "fill"
    fields: list[FieldValue] = Field(min_length=1, max_length=20)
    submit: bool = True


class NavigateAction(_Action):
    type: Literal["navigate"] = "navigate"
    url: str = Field(pattern=r"^(https?://|/)", max_length=2048)


class BackAction(_Action):
    type: Literal["back"] = "back"


class ScrollAction(_Action):
    type: Literal["scroll"] = "scroll"
    direction: Literal["up", "down"]


class FinishAction(_Action):
    type: Literal["finish"] = "finish"


Action = Annotated[
    ClickAction
    | TypeAction
    | SelectAction
    | FillAction
    | NavigateAction
    | BackAction
    | ScrollAction
    | FinishAction,
    Field(discriminator="type"),
]
ElementAction = ClickAction | TypeAction | SelectAction

# --------------------------------------------------------------------------- observation


class Constraints(Strict):
    min: str | None = None
    max: str | None = None
    minlength: int | None = None
    maxlength: int | None = None
    pattern: str | None = None


class Element(Strict):
    id: ElementId
    role: str
    tag: str
    label: str = Field(max_length=200)
    type: str | None = None
    href: str | None = Field(default=None, max_length=2048)
    value: str | None = Field(default=None, max_length=200)
    options: list[str] | None = None
    required: bool | None = None
    disabled: bool | None = None
    invalid: str | None = Field(default=None, max_length=200)  # browser validation message
    constraints: Constraints | None = None
    form_id: str | None = None


class Viewport(Strict):
    width: int = Field(ge=1)
    height: int = Field(ge=1)
    scroll_y: int = Field(ge=0)
    page_height: int = Field(ge=1)


class Form(Strict):
    id: str
    name: str | None = None
    field_ids: list[str]
    is_payment: bool | None = None


class Observation(Strict):
    step: int = Field(ge=0)
    url: str
    title: str = Field(max_length=300)
    viewport: Viewport
    elements: list[Element] = Field(max_length=150)
    forms: list[Form] | None = None
    messages: list[str] | None = None

    def element(self, element_id: str) -> Element | None:
        return next((e for e in self.elements if e.id == element_id), None)

    def form_of(self, element: Element) -> Form | None:
        if element.form_id is None or not self.forms:
            return None
        return next((f for f in self.forms if f.id == element.form_id), None)


# --------------------------------------------------------------------------- findings and bugs


class Finding(BaseModel):
    """What a detector reports for one step; the BugTracker turns findings into bugs."""

    category: BugCategory
    severity: Severity
    title: str = Field(min_length=3, max_length=200)
    description: str
    url: str  # the page where the bug was seen
    location: str | None = None  # URL that identifies the bug, if not the page (e.g. a request)
    signature: str  # category-specific part of the fingerprint (agent-design §9)
    detector: str
    evidence: dict[str, object] = Field(default_factory=dict)
    confidence: float = Field(default=1.0, ge=0, le=1)
    element_id: str | None = None


class BugRecord(BaseModel):
    fingerprint: str
    category: BugCategory
    severity: Severity
    title: str
    description: str
    url: str
    detector: str
    confidence: float
    evidence: dict[str, object]
    reproduction_steps: list[str]
    first_step: int
    occurrences: int = 1
    screenshot: bytes | None = Field(default=None, repr=False, exclude=True)


class StepRecord(BaseModel):
    index: int
    url_before: str
    url_after: str
    action: Action | None
    target_label: str | None = None
    field_labels: list[str] | None = None  # a fill action's fields, in order
    outcome: StepOutcome
    error: str | None = None
    # What the agent should know about a successful step, e.g. that a submission was refused.
    note: str | None = None
    duration_ms: int
    llm_calls: int = 0
    invalid_llm_outputs: int = 0
    used_fallback: bool = False
    bug_fingerprints: list[str] = Field(default_factory=list)
    screenshot: bytes | None = Field(default=None, repr=False, exclude=True)
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
