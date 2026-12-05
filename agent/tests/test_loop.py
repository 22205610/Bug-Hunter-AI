"""The agent loop end to end on the demo shop, with scripted LLMs instead of a model.

Covers the happy path (deterministic planted bugs found, nothing on the clean shop) and the
NFR-5 fault list: invalid LLM output, LLM outage, navigation timeout, a broken page, detector
errors, cancel, step and time limits, blocked actions and a browser that will not start."""

import json
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin

import pytest
from playwright.async_api import Error as PlaywrightError

from bughunter_agent.browser.observe import observe as real_observe
from bughunter_agent.browser.session import BrowserSession
from bughunter_agent.detectors.base import BaseDetector, RunContext, StepContext
from bughunter_agent.llm.base import LLMRequest, ProviderUnavailableError
from bughunter_agent.llm.chain import ProviderChain
from bughunter_agent.llm.fake import ScriptedProvider
from bughunter_agent.loop import AgentLoop, RunConfig, RunResult
from bughunter_agent.models import BugCategory, Finding, RunStatus, Severity, StepOutcome
from bughunter_agent.sinks import CancelAfterSteps, EventCancel, MemorySink

Move = tuple[Any, ...]
NO_FINDINGS = json.dumps({"findings": []})


class Tour:
    """A scripted 'LLM' that follows moves, finding element IDs by label in the step prompt.

    Moves: ("click", label), ("type", label, text, submit), ("go", path), ("scroll",),
    ("back",), ("finish",). After the last move it scrolls (``then="scroll"``) or finishes."""

    def __init__(self, moves: list[Move], then: str = "finish") -> None:
        self.moves = list(moves)
        self.then = then

    def __call__(self, request: LLMRequest) -> str:
        prompt = request.messages[-1].text
        move = self.moves.pop(0) if self.moves else (self.then,)
        kind, *args = move
        action: dict[str, Any] = {"type": kind, "reasoning": f"Tour step: {move}."}
        if kind == "click":
            action["element_id"] = element_id(prompt, args[0])
        elif kind == "type":
            action |= {"element_id": element_id(prompt, args[0]), "text": args[1]}
            action["submit"] = args[2]
        elif kind == "go":
            action = {"type": "navigate", "url": urljoin(current_url(prompt), args[0])}
            action["reasoning"] = "Tour step."
        elif kind == "scroll":
            action["direction"] = "down"
        return json.dumps(action)


def current_url(prompt: str) -> str:
    return next(line for line in prompt.splitlines() if line.startswith("Current page: "))[14:]


def element_id(prompt: str, label: str) -> str:
    rows = [line.split(" | ") for line in prompt.splitlines() if line.startswith("e-")]
    for match in (lambda text: text == label, lambda text: label in text):
        for row in rows:
            if len(row) > 2 and match(row[2]):
                return row[0]
    raise AssertionError(f"no element labelled {label!r} in:\n{prompt}")


def agent(
    url: str,
    llm: ScriptedProvider | ProviderChain,
    *,
    judge_llm: ScriptedProvider | None = None,
    sink: MemorySink | None = None,
    **config: Any,
) -> AgentLoop:
    cancel = config.pop("cancel", None)
    options: dict[str, Any] = {"max_steps": 20, "max_duration_s": 120.0, "judges": False}
    return AgentLoop(
        RunConfig(base_url=url, **(options | config)),
        llm,
        sink=sink,
        judge_llm=judge_llm,
        cancel=cancel,
    )


def tour(*moves: Move, then: str = "finish") -> ScriptedProvider:
    return ScriptedProvider(then=Tour(list(moves), then))


def titles(result: RunResult, category: BugCategory | None = None) -> list[str]:
    return [b.title for b in result.bugs if category is None or b.category is category]


SHOP_TOUR: tuple[Move, ...] = (
    ("click", "Deals"),
    ("go", "/products/4"),
    ("go", "/products/3"),
    ("type", "Search products", "it's", True),
)


# --------------------------------------------------------------------------- happy path


async def test_tour_of_the_buggy_shop_finds_the_planted_bugs(shop: str) -> None:
    sink = MemorySink()
    result = await agent(shop, tour(*SHOP_TOUR), sink=sink, slow_page_threshold_ms=300).run()

    assert result.status is RunStatus.COMPLETED, result.message
    assert result.message is not None
    assert result.message.startswith("the agent finished")
    assert [s.outcome for s in result.steps] == [StepOutcome.SUCCESS] * 5
    assert [s.index for s in result.steps] == [1, 2, 3, 4, 5]

    found = titles(result)
    assert any(t.startswith("Uncaught error") for t in titles(result, BugCategory.CONSOLE))  # CON-1
    assert "Slow page: /deals" in " ".join(titles(result, BugCategory.PERFORMANCE))  # PERF-1
    assert "Page returns HTTP 500: GET /products/4" in found  # NET-2
    assert any("/api/products/3/reviews" in t for t in found)  # NET-3
    assert "Broken link: /shipping-returns returns HTTP 404" in found  # NET-1, at run end
    validation = [b for b in result.bugs if b.category is BugCategory.VALIDATION]
    assert [b.title for b in validation] == [
        "Submitting quote input in 'Search products' causes HTTP 500 from GET /search?q=it%27s"
    ]  # VAL-5, reported once: the network finding for the same request is shadowed
    assert not any(t.startswith("Page returns HTTP 500: GET /search") for t in found)

    val5 = validation[0]
    assert val5.reproduction_steps[-1] == "2. Type 'it's' into 'Search products' and press Enter"
    assert val5.reproduction_steps[0] == f"1. Open {shop}/products/3"
    assert val5.screenshot  # evidence for the report
    net2 = next(b for b in result.bugs if b.title.endswith("GET /products/4"))
    assert net2.severity is Severity.CRITICAL
    assert result.bugs[0].severity is Severity.CRITICAL  # most severe first

    # every bug reached the sink exactly once as new, and every step was streamed
    new = [b.fingerprint for b, is_new in sink.bugs if is_new]
    assert sorted(new) == sorted(b.fingerprint for b in result.bugs)
    assert len(sink.steps) == 5
    assert [s for s, _ in sink.statuses] == [RunStatus.RUNNING, RunStatus.COMPLETED]
    assert result.stats.steps == 5
    assert result.stats.llm_calls == 5  # 4 moves + finish; step 1 needs no LLM
    assert result.stats.invalid_llm_outputs == 0
    assert result.stats.detector_errors == 0
    assert result.stats.duration_s > 0


async def test_same_tour_on_the_clean_shop_finds_nothing(clean_shop: str) -> None:
    """No false positives from the deterministic detectors (NFR-15)."""
    result = await agent(clean_shop, tour(*SHOP_TOUR)).run()
    assert result.status is RunStatus.COMPLETED
    assert len(result.steps) == 5
    assert result.bugs == [], titles(result)


async def test_judges_report_visual_and_logic_findings(shop: str) -> None:
    """VAL-1: the buggy sign-up form takes any email, submits, and shows a new message."""
    judged = json.dumps(
        {
            "findings": [
                {
                    "title": "Invalid email accepted",
                    "description": "Sign-up said thanks for a malformed address.",
                    "severity": "low",
                    "confidence": 0.9,
                }
            ]
        }
    )

    def judge(request: LLMRequest) -> str:
        return judged if request.purpose == "logic" else NO_FINDINGS

    judge_llm = ScriptedProvider(then=judge)
    result = await agent(
        shop,
        tour(("click", "Sign up"), ("type", "Email", "not-an-email", True)),
        judge_llm=judge_llm,
        judges=True,
    ).run()
    purposes = [r.purpose for r in judge_llm.requests]
    assert purposes.count("visual") == 3  # home, sign-up, sign-up after submit: one per page state
    assert purposes.count("logic") == 1
    assert titles(result, BugCategory.VALIDATION) == ["Invalid email accepted"]
    val1 = next(b for b in result.bugs if b.category is BugCategory.VALIDATION)
    assert val1.severity is Severity.MEDIUM  # clearly invalid input: never below medium
    assert val1.evidence["field"] == "Email"
    assert result.stats.judge_calls == 4


# --------------------------------------------------------------------------- NFR-5 faults


async def test_invalid_llm_output_falls_back_and_the_run_goes_on(clean_shop: str) -> None:
    llm = ScriptedProvider(
        ["not json", "{}", '{"type": "click", "element_id": "e-ffffff", "reasoning": "x"}'],
        then=Tour([], then="finish"),
    )
    result = await agent(clean_shop, llm).run()
    assert result.status is RunStatus.COMPLETED
    assert len(result.steps) == 2
    fallback = result.steps[1]
    assert fallback.used_fallback
    assert fallback.invalid_llm_outputs == 3
    assert fallback.outcome is StepOutcome.SUCCESS
    assert result.stats.fallback_actions == 1
    assert result.stats.invalid_llm_outputs == 3


async def test_llm_outage_fails_the_run_but_keeps_its_results(shop: str) -> None:
    async def no_sleep(_: float) -> None:
        return None

    down = ScriptedProvider(then=ProviderUnavailableError("503"), name="gemini")
    chain = ProviderChain([down], sleep=no_sleep)
    result = await agent(shop, chain).run()
    assert result.status is RunStatus.FAILED
    assert result.message is not None
    assert "no LLM available" in result.message
    assert "gemini" in result.message
    assert len(result.steps) == 1  # the start page was opened and checked
    assert titles(result, BugCategory.CONSOLE)  # CON-1 is kept
    assert "Broken link: /shipping-returns returns HTTP 404" in titles(result)  # end checks ran


async def test_a_bare_provider_error_also_fails_cleanly(clean_shop: str) -> None:
    llm = ScriptedProvider(then=ProviderUnavailableError("connection refused"))
    result = await agent(clean_shop, llm).run()
    assert result.status is RunStatus.FAILED
    assert result.message == "no LLM available: connection refused"


async def test_navigation_timeout_is_a_failed_step_and_a_bug(shop: str) -> None:
    result = await agent(
        shop,
        tour(("go", "/account/orders"), ("go", "/products")),  # PERF-2: 0.7 s at test speed
        navigation_timeout_ms=300,
    ).run()
    assert result.status is RunStatus.COMPLETED
    outcomes = [s.outcome for s in result.steps]
    assert outcomes == [StepOutcome.SUCCESS, StepOutcome.FAILED, StepOutcome.SUCCESS]
    assert result.steps[1].error
    assert "Page load timed out: /account/orders" in titles(result, BugCategory.PERFORMANCE)
    assert result.stats.failed_actions == 1


async def test_a_page_that_cannot_be_observed_is_recovered(
    clean_shop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = real_observe
    calls = {"n": 0}

    async def flaky(page: Any, step: int, max_elements: int = 150) -> Any:
        calls["n"] += 1
        if calls["n"] == 3:  # after step 2's action
            await page.close()
            raise PlaywrightError("Target crashed")
        return await real(page, step, max_elements)

    monkeypatch.setattr("bughunter_agent.loop.observe", flaky)
    result = await agent(clean_shop, tour(("click", "Deals"), ("scroll",))).run()
    assert result.status is RunStatus.COMPLETED, result.message
    step2 = result.steps[1]
    assert step2.outcome is StepOutcome.FAILED
    assert step2.error is not None
    assert "reloaded the start page" in step2.error
    assert step2.url_after.rstrip("/") == clean_shop
    assert result.steps[2].outcome is StepOutcome.SUCCESS


async def test_a_page_that_cannot_be_recovered_fails_the_run(
    clean_shop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = real_observe

    async def broken(page: Any, step: int, max_elements: int = 150) -> Any:
        if step >= 2:
            raise PlaywrightError("Target crashed")
        return await real(page, step, max_elements)

    monkeypatch.setattr("bughunter_agent.loop.observe", broken)
    result = await agent(clean_shop, tour(("scroll",))).run()
    assert result.status is RunStatus.FAILED
    assert result.message is not None
    assert "cannot recover the page" in result.message
    assert len(result.steps) == 1


class Exploding(BaseDetector):
    name = "exploding"

    async def on_step(self, ctx: StepContext) -> list[Finding]:
        raise ValueError("detector bug")

    async def on_run_end(self, ctx: RunContext) -> list[Finding]:
        raise RuntimeError("end check bug")


async def test_detector_errors_are_counted_not_fatal(clean_shop: str) -> None:
    config = RunConfig(base_url=clean_shop, judges=False, max_steps=3)
    loop = AgentLoop(config, tour(("scroll",)), detectors=[Exploding()])
    result = await loop.run()
    assert result.status is RunStatus.COMPLETED
    assert len(result.steps) == 2
    assert result.stats.detector_errors == 3  # two steps and the end check


async def test_cancel_stops_between_steps(clean_shop: str) -> None:
    result = await agent(clean_shop, tour(then="scroll"), cancel=CancelAfterSteps(2)).run()
    assert result.status is RunStatus.CANCELLED
    assert result.message == "cancelled by the user"
    assert len(result.steps) == 2


async def test_cancel_before_the_first_step(clean_shop: str) -> None:
    token = EventCancel()
    token.cancel()
    result = await agent(clean_shop, tour(), cancel=token).run()
    assert result.status is RunStatus.CANCELLED
    assert result.steps == []


async def test_step_limit(clean_shop: str) -> None:
    result = await agent(clean_shop, tour(then="scroll"), max_steps=3).run()
    assert result.status is RunStatus.COMPLETED
    assert result.message == "reached the limit of 3 steps"
    assert len(result.steps) == 3


async def test_time_limit(clean_shop: str) -> None:
    result = await agent(clean_shop, tour(then="scroll"), max_steps=500, max_duration_s=3).run()
    assert result.status is RunStatus.TIMED_OUT
    assert result.message == "reached the time limit of 3 s"
    assert 1 <= len(result.steps) < 500


async def test_blocked_actions_are_recorded_and_not_run(clean_shop: str) -> None:
    result = await agent(
        clean_shop, tour(("click", "Deals"), ("click", "Products")), deny_list_regex="deals"
    ).run()
    assert result.status is RunStatus.COMPLETED
    blocked = result.steps[1]
    assert blocked.outcome is StepOutcome.BLOCKED
    assert blocked.error == "'Deals' matches the deny-list"
    assert blocked.url_after == blocked.url_before
    assert result.steps[2].url_after == f"{clean_shop}/products"
    assert result.stats.blocked_actions == 1


async def test_a_browser_that_cannot_start_fails_the_run(
    clean_shop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuse(self: BrowserSession) -> BrowserSession:
        raise PlaywrightError("Executable doesn't exist\nmore details")

    monkeypatch.setattr(BrowserSession, "__aenter__", refuse)
    sink = MemorySink()
    result = await agent(clean_shop, tour(), sink=sink).run()
    assert result.status is RunStatus.FAILED
    assert result.message == "browser error: Executable doesn't exist"
    assert sink.statuses[-1] == (RunStatus.FAILED, result.message)


async def test_memory_sink_logs_a_readable_line_per_event(clean_shop: str) -> None:
    lines: list[str] = []
    log: Callable[[str], None] = lines.append
    await agent(clean_shop, tour(("click", "Deals")), sink=MemorySink(log=log)).run()
    assert lines[0] == "run running"
    assert lines[1].startswith("step  1 success")
    assert '"Deals"' in lines[2]
    assert lines[2].endswith("-> /deals")
    assert lines[-1].startswith("run completed: the agent finished")
