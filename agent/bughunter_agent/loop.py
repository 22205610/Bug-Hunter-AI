"""The agent loop: Observe -> Think -> Act -> Check, until finish, a limit or cancel (§1-§3).

Nothing inside a step can end the run (NFR-5): failed actions, broken pages, detector errors and
judge failures all become recorded outcomes. Only two things are fatal - every LLM provider is
down, or the browser cannot start - and then the run ends as ``failed`` with its steps and bugs
kept.
"""

import contextlib
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urldefrag

from playwright.async_api import Error as PlaywrightError

from bughunter_agent import detectors as detector_registry
from bughunter_agent.actions import same_origin
from bughunter_agent.browser.executor import ActResult, execute
from bughunter_agent.browser.observe import Snapshot, observe
from bughunter_agent.browser.session import BrowserConfig, BrowserSession, Evidence
from bughunter_agent.bugs import BugTracker
from bughunter_agent.credentials import PASSWORD, PLACEHOLDERS, Credentials
from bughunter_agent.detectors import Detector, DetectorConfig, RunContext, StepContext
from bughunter_agent.detectors.validation import rejection
from bughunter_agent.guardrails import DEFAULT_DENY_LIST, Guard
from bughunter_agent.inputs import VALID, TypedInput, classify
from bughunter_agent.judge import Judge
from bughunter_agent.llm.base import LLMError, LLMProvider
from bughunter_agent.llm.redact import RedactingProvider
from bughunter_agent.models import (
    Action,
    BugCategory,
    BugRecord,
    ClickAction,
    FillAction,
    Finding,
    FinishAction,
    NavigateAction,
    Observation,
    RunStatus,
    SelectAction,
    StepOutcome,
    StepRecord,
    TypeAction,
)
from bughunter_agent.planner import Decision, Planner
from bughunter_agent.prompts import PROMPT_VERSION, path_of, short
from bughunter_agent.sinks import CancelToken, EventSink, MemorySink, NeverCancel, RedactingSink

log = logging.getLogger(__name__)
ALL_CATEGORIES = tuple(BugCategory)


@dataclass(frozen=True)
class RunConfig:
    base_url: str
    max_steps: int = 30
    max_duration_s: float = 300.0
    detectors: tuple[BugCategory, ...] = ALL_CATEGORIES
    visual_judge: bool = False  # LLM screenshot judge: opt-in (FR-22, ADR 0012)
    logic_judge: bool = True  # LLM judge for invalid input that was accepted (FR-23)
    focus: str | None = None
    deny_list_regex: str = DEFAULT_DENY_LIST
    headless: bool = True
    slow_page_threshold_ms: int = 3_000
    navigation_timeout_ms: int = 15_000
    action_timeout_ms: int = 10_000
    visual_confidence_threshold: float = 0.6
    history_window: int = 8
    max_elements: int = 150
    max_repairs: int = 2
    judge_time_reserve: float = 0.2  # skip judges in the last 20% of the time budget
    prompt_version: str = PROMPT_VERSION
    # A saved test account for the site (FR-5, ADR 0017). Never printed or compared.
    credentials: Credentials | None = field(default=None, repr=False, compare=False)


@dataclass
class RunStats:
    steps: int = 0
    llm_calls: int = 0
    invalid_llm_outputs: int = 0
    fallback_actions: int = 0
    blocked_actions: int = 0
    failed_actions: int = 0
    judge_calls: int = 0
    judge_invalid_outputs: int = 0
    detector_errors: int = 0
    duration_s: float = 0.0


@dataclass
class RunResult:
    status: RunStatus
    message: str | None
    config: RunConfig
    steps: list[StepRecord] = field(default_factory=list)
    bugs: list[BugRecord] = field(default_factory=list)
    stats: RunStats = field(default_factory=RunStats)
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    llm: str = ""


class AgentLoop:
    def __init__(
        self,
        config: RunConfig,
        llm: LLMProvider,
        *,
        sink: EventSink | None = None,
        cancel: CancelToken | None = None,
        detectors: Sequence[Detector] | None = None,
        judge_llm: LLMProvider | None = None,
    ) -> None:
        self.config = config
        self.llm_name = getattr(llm, "name", type(llm).__name__)
        self.sink: EventSink = sink or MemorySink()
        self.credentials = config.credentials
        if self.credentials is not None:
            # From here on nothing reaches the LLM or the sink with the real values in it.
            redact = self.credentials.redact
            llm = RedactingProvider(llm, redact)
            judge_llm = RedactingProvider(judge_llm, redact) if judge_llm else None
            self.sink = RedactingSink(self.sink, redact)
        self.cancel: CancelToken = cancel or NeverCancel()
        self.guard = Guard(
            config.base_url, config.deny_list_regex, login=self.credentials is not None
        )
        self.planner = Planner(
            llm,
            config.base_url,
            self.guard,
            max_steps=config.max_steps,
            max_repairs=config.max_repairs,
            history_window=config.history_window,
            focus=config.focus,
            deny_list=config.deny_list_regex,
            login=self.credentials is not None,
        )
        self.judge = (
            Judge(judge_llm or llm, config.visual_confidence_threshold)
            if config.visual_judge or config.logic_judge
            else None
        )
        self.detectors = (
            list(detectors) if detectors is not None else detector_registry.build(config.detectors)
        )
        self.detector_config = DetectorConfig(
            slow_page_threshold_ms=config.slow_page_threshold_ms,
            visual_confidence_threshold=config.visual_confidence_threshold,
        )
        self.tracker = BugTracker(config.base_url)
        self.run_ctx = RunContext(config.base_url, self.detector_config)
        self.history: list[StepRecord] = []
        self.visited: list[str] = []
        # Typed values not submitted yet, per page and form: form IDs are positions on a page
        # (the header search is form-1 everywhere), so the page is part of the key.
        self.pending_inputs: dict[tuple[str, str | None], list[TypedInput]] = {}
        # Forms seen per (page, form id), described for the prompt; and those submitted.
        # Forms per page -> (path, what they are); which were sent, and which with an edge case.
        self.forms_seen: dict[tuple[str, str], tuple[str, str]] = {}
        self.forms_submitted: set[tuple[str, str]] = set()
        self.forms_edge_tested: set[tuple[str, str]] = set()
        self.stats = RunStats()
        self.password_typed = False  # the saved login was used (ADR 0017)
        self._start = 0.0

    # ------------------------------------------------------------------ public

    async def run(self) -> RunResult:
        started_at = datetime.now(UTC)
        self._start = time.monotonic()
        await self.sink.run_status(RunStatus.RUNNING)
        status, message = RunStatus.FAILED, "unknown error"
        browser = BrowserConfig(
            base_url=self.config.base_url,
            headless=self.config.headless,
            action_timeout_ms=self.config.action_timeout_ms,
            navigation_timeout_ms=self.config.navigation_timeout_ms,
        )
        try:
            async with BrowserSession(browser) as session:
                status, message = await self._steps(session)
                await self._run_end_checks()
        except PlaywrightError as exc:
            status, message = RunStatus.FAILED, f"browser error: {str(exc).splitlines()[0]}"
        self.stats.duration_s = round(time.monotonic() - self._start, 2)
        message = self._redact(message) if message else message  # the job stores it
        await self.sink.run_status(status, message)
        return RunResult(
            status=status,
            message=message,
            config=self.config,
            steps=list(self.history),
            bugs=sorted(self.tracker.bugs.values(), key=lambda b: (-b.severity.rank, b.first_step)),
            stats=self.stats,
            started_at=started_at,
            llm=self.llm_name,
        )

    # ------------------------------------------------------------------ loop

    def _elapsed(self) -> float:
        return time.monotonic() - self._start

    async def _limits(self) -> tuple[RunStatus, str] | None:
        if await self.cancel.is_cancelled():
            return RunStatus.CANCELLED, "cancelled by the user"
        if len(self.history) >= self.config.max_steps:
            return RunStatus.COMPLETED, f"reached the limit of {self.config.max_steps} steps"
        if self._elapsed() >= self.config.max_duration_s:
            return (
                RunStatus.TIMED_OUT,
                f"reached the time limit of {self.config.max_duration_s:g} s",
            )
        return None

    async def _steps(self, session: BrowserSession) -> tuple[RunStatus, str]:
        snapshot = await observe(session.page, 0, self.config.max_elements)  # about:blank
        start = NavigateAction(url=self.config.base_url, reasoning="Open the start page.")
        first = True
        while True:
            stop = await self._limits()
            if stop is not None:
                return stop
            step_start = time.monotonic()
            if first:
                decision = Decision(action=start)
                first = False
            else:
                try:
                    decision = await self.planner.decide(
                        snapshot,
                        history=self.history,
                        visited=self.visited,
                        bug_titles=self.tracker.titles,
                        seconds_left=max(0.0, self.config.max_duration_s - self._elapsed()),
                        unsubmitted={
                            form: [i.label for i in inputs]
                            for (page, form), inputs in self.pending_inputs.items()
                            if inputs and page == page_of(snapshot.observation.url)
                        },
                        sign_in=self.credentials is not None and not self.password_typed,
                        frontier=self._frontier(snapshot.observation.url),
                        untested_forms=self._untested_forms(),
                    )
                except LLMError as exc:  # a chain only raises once every provider failed
                    return RunStatus.FAILED, f"no LLM available: {exc}"
                self._count(decision)
                if isinstance(decision.action, FinishAction):
                    return RunStatus.COMPLETED, f"the agent finished: {decision.action.reasoning}"
            snapshot = await self._step(session, snapshot, decision, step_start)

    async def _step(
        self, session: BrowserSession, before: Snapshot, decision: Decision, step_start: float
    ) -> Snapshot:
        action = decision.action
        index = len(self.history) + 1
        observation = before.observation
        target = (
            observation.element(action.element_id)
            if isinstance(action, ClickAction | TypeAction | SelectAction)
            else None
        )
        label = target.label if target else None
        field_labels = None
        if isinstance(action, FillAction):
            fields = [observation.element(f.element_id) for f in action.fields]
            field_labels = [e.label if e else "" for e in fields]
            target = fields[0]
            form = observation.form_of(target) if target else None
            label = form.name if form and form.name else None
        blocked = self.guard.check(action, observation)
        if blocked is not None:
            self.stats.blocked_actions += 1
            await self._record(
                StepRecord(
                    index=index,
                    url_before=observation.url,
                    url_after=observation.url,
                    action=action,
                    target_label=label,
                    field_labels=field_labels,
                    outcome=StepOutcome.BLOCKED,
                    error=blocked,
                    duration_ms=int((time.monotonic() - step_start) * 1000),
                    llm_calls=decision.llm_calls,
                    invalid_llm_outputs=decision.invalid_outputs,
                    used_fallback=decision.used_fallback,
                    screenshot=before.screenshot,
                ),
                [],
            )
            return before

        session.start_step()
        result = await execute(session, action, index, self.credentials)
        evidence = session.finish_step()
        after, recovered = await self._observe_after(session, index)
        if recovered:
            result = ActResult(StepOutcome.FAILED, recovered, result.duration_ms)
        if result.outcome is StepOutcome.FAILED:
            self.stats.failed_actions += 1
        typed = (
            [action.text]
            if isinstance(action, TypeAction)
            else [f.value for f in action.fields]
            if isinstance(action, FillAction)
            else []
        )
        if PASSWORD in typed and result.outcome is StepOutcome.SUCCESS:
            self.password_typed = True
        self._track_links(after.observation, evidence)
        self._track_forms(after.observation)
        sent_before = set(self.forms_submitted), set(self.forms_edge_tested)
        submitted = self._track_inputs(action, observation, result.outcome)
        note, browser_refused = refusal(submitted, after)
        if browser_refused:
            # The browser stopped it: nothing reached the site, so the form is not tested yet.
            self.forms_submitted, self.forms_edge_tested = sent_before
        ctx = StepContext(
            step=index,
            base_url=self.config.base_url,
            action=action,
            target=target,
            outcome=result.outcome,
            before=before,
            after=after,
            evidence=evidence,
            config=self.detector_config,
            judge=self.judge,
            visual_judge=self.config.visual_judge,
            logic_judge=self.config.logic_judge,
            submitted_inputs=submitted,
            page_text=await self._page_text(session) if submitted else "",
            judges_allowed=self._elapsed()
            < (1 - self.config.judge_time_reserve) * self.config.max_duration_s,
        )
        findings: list[Finding] = []
        for detector in self.detectors:
            try:
                findings += await detector.on_step(ctx)
            except (LLMError, PlaywrightError, ValueError, KeyError, TypeError) as exc:
                self.stats.detector_errors += 1
                log.warning("detector %s failed: %s", detector.name, self._redact(str(exc)))
        record = StepRecord(
            index=index,
            url_before=observation.url,
            url_after=after.observation.url,
            action=action,
            target_label=label,
            field_labels=field_labels,
            outcome=result.outcome,
            error=result.error,
            note=note,
            duration_ms=int((time.monotonic() - step_start) * 1000),
            llm_calls=decision.llm_calls,
            invalid_llm_outputs=decision.invalid_outputs,
            used_fallback=decision.used_fallback,
            screenshot=after.screenshot,
        )
        await self._record(record, findings, after.screenshot)
        if after.observation.url not in self.visited:
            self.visited.append(after.observation.url)
        return after

    async def _record(
        self, record: StepRecord, findings: list[Finding], screenshot: bytes | None = None
    ) -> None:
        self.history.append(record)
        self.stats.steps = len(self.history)
        results = self.tracker.add(
            findings, step=record.index, history=self.history, screenshot=screenshot
        )
        record.bug_fingerprints = [bug.fingerprint for bug, _ in results]
        await self.sink.step_completed(record)
        for bug, is_new in results:
            await self.sink.bug_found(bug, is_new)

    async def _run_end_checks(self) -> None:
        findings: list[Finding] = []
        for detector in self.detectors:
            try:
                findings += await detector.on_run_end(self.run_ctx)
            except Exception as exc:
                self.stats.detector_errors += 1
                log.warning(
                    "detector %s failed at run end: %s", detector.name, self._redact(str(exc))
                )
        for bug, is_new in self.tracker.add(
            findings, step=len(self.history), history=[], screenshot=None
        ):
            await self.sink.bug_found(bug, is_new)
        if self.judge is not None:
            self.stats.judge_calls = self.judge.stats.calls
            self.stats.judge_invalid_outputs = self.judge.stats.invalid_outputs

    # ------------------------------------------------------------------ helpers

    def _redact(self, text: str) -> str:
        return self.credentials.redact(text) if self.credentials else text

    def _count(self, decision: Decision) -> None:
        self.stats.llm_calls += decision.llm_calls
        self.stats.invalid_llm_outputs += decision.invalid_outputs
        self.stats.fallback_actions += int(decision.used_fallback)

    async def _observe_after(
        self, session: BrowserSession, index: int
    ) -> tuple[Snapshot, str | None]:
        """Observe after acting; if the page is broken, reload the start page (state Recover)."""
        try:
            return await observe(session.page, index, self.config.max_elements), None
        except PlaywrightError as exc:
            problem = (
                f"page could not be observed ({str(exc).splitlines()[0]}); reloaded the start page"
            )
        try:
            await session.recover()
            return await observe(session.page, index, self.config.max_elements), problem
        except PlaywrightError as exc:
            raise PlaywrightError(f"cannot recover the page: {exc}") from exc

    def _track_links(self, observation: Observation, evidence: Evidence) -> None:
        for element in observation.elements:
            if element.href and same_origin(element.href, self.config.base_url):
                self.run_ctx.links.setdefault(urldefrag(element.href).url, observation.url)
        for response in evidence.responses:
            if response.resource_type == "document":
                self.run_ctx.statuses[urldefrag(response.url).url] = response.status

    def _track_inputs(
        self, action: Action, observation: Observation, outcome: StepOutcome
    ) -> list[TypedInput]:
        """Remember typed values per form; return the inputs of a form this action submitted."""
        if outcome is not StepOutcome.SUCCESS:
            return []
        if isinstance(action, TypeAction):
            key = self._typed(action.element_id, action.text, observation)
            if key is not None and action.submit:
                return self._submitted(key)
            return []
        if isinstance(action, FillAction):
            keys = [self._typed(f.element_id, f.value, observation) for f in action.fields]
            if action.submit and keys and keys[-1] is not None:
                return self._submitted(keys[-1])
            return []
        if isinstance(action, ClickAction):
            element = observation.element(action.element_id)
            if element is not None and element.form_id and element.role == "button":
                return self._submitted((page_of(observation.url), element.form_id))
        return []

    def _typed(
        self, element_id: str, value: str, observation: Observation
    ) -> tuple[str, str | None] | None:
        """Record one typed value as pending in its form; the form's key, or None."""
        element = observation.element(element_id)
        if element is None:
            return None
        key = (page_of(observation.url), element.form_id)
        pending = self.pending_inputs.setdefault(key, [])
        pending[:] = [i for i in pending if i.element_id != element.id]
        pending.append(
            TypedInput(
                element_id=element.id,
                label=element.label,
                value=value,
                # The saved login is a valid value by definition, not an edge case to judge.
                input_class=VALID if value in PLACEHOLDERS else classify(value, element, pending),
                form_id=element.form_id,
                input_type=element.type,
            )
        )
        return key

    def _submitted(self, key: tuple[str, str | None]) -> list[TypedInput]:
        page, form = key
        inputs = self.pending_inputs.pop(key, [])
        if form is not None:
            self.forms_submitted.add((page, form))
            if any(i.is_edge_case for i in inputs):
                self.forms_edge_tested.add((page, form))
        return inputs

    def _track_forms(self, observation: Observation) -> None:
        """Remember the forms on this page (not payment forms) for the 'never submitted' list."""
        page = page_of(observation.url)
        for form in observation.forms or []:
            if form.is_payment or (page, form.id) in self.forms_seen:
                continue
            labels = [
                e.label
                for e in observation.elements
                if e.form_id == form.id and e.role != "button" and e.label
            ]
            # Field labels say more to the model than a form's name (often its URL or id).
            what = ", ".join(short(label, 20) for label in labels[:4]) or form.name or form.id
            self.forms_seen[(page, form.id)] = (path_of(page), short(what, 60))

    def _untested_forms(self) -> list[str]:
        """Forms never sent with an edge case: first those sent only with valid values (the
        model knows them and tends to move on), then those never sent. The same form on many
        pages (one template) is listed once, and not at all once one copy had an edge case."""
        done = {self.forms_seen[k][1] for k in self.forms_edge_tested if k in self.forms_seen}
        valid_only: dict[str, str] = {}
        never: dict[str, str] = {}
        for key, (path, what) in self.forms_seen.items():
            if what in done or key in self.forms_edge_tested:
                continue
            if key in self.forms_submitted:
                valid_only.setdefault(what, f"{path}: {what} (sent only with valid values)")
            elif what not in valid_only:
                never.setdefault(what, f"{path}: {what} (never sent)")
        return list(valid_only.values()) + [t for w, t in never.items() if w not in valid_only]

    def _frontier(self, current: str) -> list[str]:
        """Same-site pages linked from somewhere but never opened, in the order found."""
        visited = {page_of(u) for u in self.visited} | {page_of(current)}
        deny = self.guard.deny
        return [
            u
            for u in self.run_ctx.links
            if page_of(u) not in visited and not (deny and deny.search(path_of(u)))
        ]

    @staticmethod
    async def _page_text(session: BrowserSession) -> str:
        with contextlib.suppress(PlaywrightError):
            text = await session.page.evaluate("document.body ? document.body.innerText : ''")
            return str(text)[:3000]
        return ""


def refusal(submitted: list[TypedInput], after: Snapshot) -> tuple[str | None, bool]:
    """A note for the planner when a submission was refused, and whether the browser (not the
    site) refused it. Without it the model takes the step for a success and repeats it."""
    # The edge-case fields first: a message such as "passwords do not match" names both fields.
    for inp in sorted(submitted, key=lambda i: not i.is_edge_case):
        reason = rejection(inp, after)
        if reason is None:
            continue
        blocked = reason.startswith("the browser")
        verb = "not sent" if blocked else "refused"
        return f"{verb}: '{short(inp.label, 30)}': {reason}", blocked
    return None, False


def page_of(url: str) -> str:
    """A page without query or fragment: where a form lives."""
    return urldefrag(url).url.split("?", 1)[0]
