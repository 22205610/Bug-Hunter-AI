"""LLM judges and every detector, on synthetic evidence (FR-19..FR-23)."""

import json
from typing import Any

import httpx
import pytest

from bughunter_agent import detectors
from bughunter_agent import judge as judge_module
from bughunter_agent.browser.observe import LayoutIssue, Snapshot
from bughunter_agent.browser.session import ConsoleEntry, Evidence, FailedRequest, ResponseEntry
from bughunter_agent.detectors.base import (
    BaseDetector,
    DetectorConfig,
    RunContext,
    StepContext,
    bounded_llm_severity,
)
from bughunter_agent.detectors.console import ConsoleErrorDetector
from bughunter_agent.detectors.layout import LayoutDetector
from bughunter_agent.detectors.network import (
    BrokenLinkDetector,
    NetworkErrorDetector,
    severity_for,
)
from bughunter_agent.detectors.performance import PerformanceDetector
from bughunter_agent.detectors.validation import ValidationDetector, names_field, rejection
from bughunter_agent.detectors.visual import VisualDetector
from bughunter_agent.inputs import TypedInput
from bughunter_agent.judge import Judge
from bughunter_agent.llm.base import DegenerateOutputError
from bughunter_agent.llm.fake import ScriptedProvider
from bughunter_agent.models import (
    BugCategory,
    Element,
    Observation,
    Severity,
    StepOutcome,
    Viewport,
)

BASE = "http://shop.test"
CONFIG = DetectorConfig()


def snapshot(
    url: str = f"{BASE}/",
    ids: tuple[str, ...] = ("e-000001",),
    messages: tuple[str, ...] = ("Saved.",),
) -> Snapshot:
    observation = Observation(
        step=1,
        url=url,
        title="Shop",
        viewport=Viewport(width=1280, height=800, scroll_y=0, page_height=800),
        elements=[Element(id=i, role="link", tag="a", label=f"link {i}") for i in ids],
        messages=list(messages),
    )
    return Snapshot(observation, b"jpeg")


def ctx(
    evidence: Evidence | None = None,
    *,
    after: Snapshot | None = None,
    judge: Judge | None = None,
    inputs: tuple[TypedInput, ...] = (),
    judges_allowed: bool = True,
    before_url: str = f"{BASE}/signup",
) -> StepContext:
    return StepContext(
        step=1,
        base_url=BASE,
        action=None,
        target=None,
        outcome=StepOutcome.SUCCESS,
        before=snapshot(before_url),
        after=after,
        evidence=evidence or Evidence(),
        config=CONFIG,
        judge=judge,
        submitted_inputs=inputs,
        page_text="Welcome aboard!",
        judges_allowed=judges_allowed,
    )


def judged(*items: dict[str, Any]) -> str:
    return json.dumps({"findings": list(items)})


def item(
    title: str = "Heading overlaps subtitle",
    severity: str = "medium",
    confidence: float = 0.9,
) -> dict[str, Any]:
    return {
        "title": title,
        "description": "The text is drawn on top of other text.",
        "severity": severity,
        "confidence": confidence,
    }


EMAIL = TypedInput("e-000002", "Email", "not-an-email", "invalid-email", "signup", "email")
NAME = TypedInput("e-000003", "Name", "Ann", "valid", "signup", "text")


# --------------------------------------------------------------------------- judge


async def test_judge_keeps_confident_findings_only() -> None:
    llm = ScriptedProvider([judged(item(), item("Faint text", confidence=0.3))])
    judge = Judge(llm, confidence_threshold=0.6)
    found = await judge.visual(f"{BASE}/", b"jpeg")
    assert [f.title for f in found] == ["Heading overlaps subtitle"]
    assert judge.stats.calls == 1
    assert judge.stats.discarded_low_confidence == 1
    request = llm.requests[0]
    assert request.temperature == 0.0
    assert request.purpose == "visual"
    assert request.messages[0].images == (b"jpeg",)
    assert request.json_schema is not None


@pytest.mark.parametrize(
    "reply",
    [
        "I think the page looks fine.",
        json.dumps({"findings": [{"title": "x"}]}),
        json.dumps({"bugs": []}),
    ],
)
async def test_judge_treats_invalid_answers_as_no_finding(reply: str) -> None:
    judge = Judge(ScriptedProvider([reply]))
    assert await judge.visual(BASE, b"jpeg") == []
    assert judge.stats.invalid_outputs == 1


async def test_judge_accepts_json_in_a_code_fence() -> None:
    judge = Judge(ScriptedProvider(["```json\n" + judged(item()) + "\n```"]))
    assert len(await judge.visual(BASE, b"jpeg")) == 1


async def test_logic_judge_prompt_describes_the_submission() -> None:
    llm = ScriptedProvider([judged()])
    judge = Judge(llm)
    assert (
        await judge.logic(
            url_before=f"{BASE}/signup",
            url_after=f"{BASE}/signup",
            status=200,
            inputs=[EMAIL, NAME],
            messages=["Thanks for signing up!"],
            page_text="Welcome",
        )
        == []
    )
    prompt = llm.requests[0].messages[0].text
    assert "Email: 'not-an-email' (invalid-email)" in prompt
    assert "Thanks for signing up!" in prompt
    assert "200" in prompt
    assert llm.requests[0].purpose == "logic"


async def test_logic_judge_prompt_handles_missing_details() -> None:
    llm = ScriptedProvider([judged()])
    await Judge(llm).logic(
        url_before=BASE, url_after=BASE, status=None, inputs=[], messages=[], page_text=""
    )
    prompt = llm.requests[0].messages[0].text
    assert "unknown" in prompt
    assert "(none)" in prompt
    assert "(empty)" in prompt


# --------------------------------------------------------------------------- registry


def test_registry_builds_fresh_detectors_per_category() -> None:
    built = detectors.build(["network", BugCategory.CONSOLE])
    assert [type(d) for d in built] == [
        NetworkErrorDetector,
        BrokenLinkDetector,
        ConsoleErrorDetector,
    ]
    assert detectors.build(["visual"])[0] is not detectors.build(["visual"])[0]
    assert {d.category for d in detectors.build(list(BugCategory))} == set(BugCategory)


async def test_base_detector_reports_nothing() -> None:
    base = BaseDetector()
    assert await base.on_step(ctx()) == []
    assert await base.on_run_end(RunContext(BASE, CONFIG)) == []


@pytest.mark.parametrize(
    ("proposed", "minimum", "expected"),
    [
        ("critical", Severity.LOW, Severity.HIGH),
        ("high", Severity.LOW, Severity.HIGH),
        ("low", Severity.LOW, Severity.LOW),
        ("low", Severity.MEDIUM, Severity.MEDIUM),
        ("nonsense", Severity.LOW, Severity.MEDIUM),
    ],
)
def test_llm_severity_is_bounded(proposed: str, minimum: Severity, expected: Severity) -> None:
    assert bounded_llm_severity(proposed, minimum) is expected


# --------------------------------------------------------------------------- console


async def test_console_detector() -> None:
    evidence = Evidence(
        page_errors=["TypeError: x is undefined"],
        console=[
            ConsoleEntry("error", "Cart failed at line 12", f"{BASE}/static/app.js"),
            ConsoleEntry("error", "Failed to load resource: 404", f"{BASE}/missing"),
            ConsoleEntry("error", "tracker broke", "https://cdn.other.test/t.js"),
            ConsoleEntry("warning", "deprecated API", f"{BASE}/static/app.js"),
            ConsoleEntry("error", "inline error", ""),
        ],
    )
    found = await ConsoleErrorDetector().on_step(ctx(evidence, after=snapshot()))
    assert [(f.severity, f.title) for f in found] == [
        (Severity.HIGH, "Uncaught error: TypeError: x is undefined"),
        (Severity.MEDIUM, "Console error: Cart failed at line 12"),
        (Severity.MEDIUM, "Console error: inline error"),
    ]
    assert found[1].signature == "cart failed at line #|app.js"
    assert found[0].url == f"{BASE}/"


# --------------------------------------------------------------------------- network


@pytest.mark.parametrize(
    ("status", "kind", "expected"),
    [
        (500, "document", Severity.CRITICAL),
        (503, "xhr", Severity.HIGH),
        (404, "document", Severity.MEDIUM),
        (404, "fetch", Severity.LOW),
        (403, "document", Severity.LOW),
    ],
)
def test_network_severity(status: int, kind: str, expected: Severity) -> None:
    assert severity_for(status, kind) is expected


async def test_network_detector() -> None:
    evidence = Evidence(
        responses=[
            ResponseEntry(f"{BASE}/products/3", 500, "GET", "document"),
            ResponseEntry(f"{BASE}/api/products/4/reviews", 404, "GET", "fetch"),
            ResponseEntry(f"{BASE}/products/4", 200, "GET", "document"),
            ResponseEntry(f"{BASE}/img/x.png", 404, "GET", "image"),
            ResponseEntry("https://api.other.test/x", 500, "GET", "fetch"),
        ],
        failed_requests=[
            FailedRequest(f"{BASE}/api/newsleter", "POST", "fetch", "net::ERR_CONNECTION_RESET"),
            FailedRequest(f"{BASE}/next", "GET", "document", "net::ERR_ABORTED"),
            FailedRequest(f"{BASE}/font.woff", "GET", "font", "net::ERR_FAILED"),
        ],
    )
    found = await NetworkErrorDetector().on_step(ctx(evidence, after=snapshot()))
    assert [(f.severity, f.title) for f in found] == [
        (Severity.CRITICAL, "Page returns HTTP 500: GET /products/3"),
        (Severity.LOW, "Request returns HTTP 404: GET /api/products/4/reviews"),
        (
            Severity.MEDIUM,
            "Request failed: POST /api/newsleter (net::ERR_CONNECTION_RESET)",
        ),
    ]
    assert found[0].signature == "GET /products/:id 5xx"
    assert found[0].location == f"{BASE}/products/3"
    assert found[2].signature == "POST /api/newsleter failed"


def link_client(statuses: dict[str, int | Exception]) -> tuple[httpx.AsyncClient, list[str]]:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        result = statuses[request.url.path]
        if isinstance(result, Exception):
            raise result
        if request.method == "HEAD" and result == 999:
            return httpx.Response(405)
        return httpx.Response(200 if result == 999 else result)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), calls


async def test_broken_link_detector() -> None:
    client, calls = link_client(
        {
            "/shipping-returns": 404,
            "/about": 200,
            "/no-head": 999,  # HEAD not allowed -> GET says 200
            "/down": httpx.ConnectError("refused"),
        }
    )
    run = RunContext(
        BASE,
        CONFIG,
        links={
            f"{BASE}/shipping-returns": f"{BASE}/",
            f"{BASE}/about": f"{BASE}/",
            f"{BASE}/no-head": f"{BASE}/",
            f"{BASE}/down": f"{BASE}/",
            f"{BASE}/visited-broken": f"{BASE}/deals",
            f"{BASE}/visited-ok": f"{BASE}/",
            "https://other.test/x": f"{BASE}/",
        },
        statuses={f"{BASE}/visited-broken": 404, f"{BASE}/visited-ok": 200},
    )
    async with client:
        found = await BrokenLinkDetector(client).on_run_end(run)
    assert sorted((f.location, f.url, f.severity) for f in found) == [
        (f"{BASE}/shipping-returns", f"{BASE}/", Severity.MEDIUM),
        (f"{BASE}/visited-broken", f"{BASE}/deals", Severity.MEDIUM),
    ]
    assert "GET /no-head" in calls
    assert not any("visited" in c or "other" in c for c in calls)  # known or cross-origin


async def test_broken_link_detector_respects_the_limit_and_owns_its_client() -> None:
    run = RunContext(
        BASE,
        DetectorConfig(broken_link_limit=0),
        links={f"{BASE}/x": f"{BASE}/"},
    )
    assert await BrokenLinkDetector().on_run_end(run) == []


# --------------------------------------------------------------------------- performance


@pytest.mark.parametrize(
    ("load_ms", "expected"),
    [(None, None), (2_900.0, None), (4_000.0, Severity.LOW), (7_000.0, Severity.MEDIUM)],
)
async def test_performance_detector(load_ms: float | None, expected: Severity | None) -> None:
    found = await PerformanceDetector().on_step(
        ctx(Evidence(load_ms=load_ms), after=snapshot(f"{BASE}/deals"))
    )
    assert [f.severity for f in found] == ([expected] if expected else [])
    if found:
        assert found[0].title == f"Slow page: /deals took {load_ms / 1000:.1f} s to load"  # type: ignore[operator]


async def test_performance_detector_reports_timeouts() -> None:
    found = await PerformanceDetector().on_step(ctx(Evidence(navigation_timeout=True)))
    assert [(f.severity, f.signature) for f in found] == [(Severity.HIGH, "timeout")]


# --------------------------------------------------------------------------- visual


async def test_visual_detector_judges_each_page_state_once() -> None:
    llm = ScriptedProvider([judged(item(severity="critical")), judged(item("Other"))])
    detector, judge = VisualDetector(), Judge(llm)
    first = await detector.on_step(ctx(after=snapshot(), judge=judge))
    again = await detector.on_step(ctx(after=snapshot(), judge=judge))
    other = await detector.on_step(ctx(after=snapshot(ids=("e-000009",)), judge=judge))
    assert [(f.severity, f.signature) for f in first] == [
        (Severity.HIGH, "heading overlaps subtitle")
    ]
    assert again == []
    assert [f.title for f in other] == ["Other"]
    assert judge.stats.calls == 2


@pytest.mark.parametrize(
    "kwargs",
    [
        {"after": None},
        {"judge": None},
        {"judges_allowed": False},
    ],
)
async def test_visual_detector_skips_without_a_judge_or_time(kwargs: dict[str, Any]) -> None:
    llm = ScriptedProvider([judged(item())])
    options: dict[str, Any] = {"after": snapshot(), "judge": Judge(llm)} | kwargs
    assert await VisualDetector().on_step(ctx(**options)) == []
    assert llm.requests == []


# --------------------------------------------------------------------------- validation


async def test_validation_ignores_valid_submissions() -> None:
    llm = ScriptedProvider([judged(item())])
    found = await ValidationDetector().on_step(
        ctx(after=snapshot(), judge=Judge(llm), inputs=(NAME,))
    )
    assert found == []
    assert llm.requests == []


async def test_validation_reports_a_server_crash_without_asking_the_llm() -> None:
    message = TypedInput("e-000004", "Message", "x" * 5000, "long", "contact", "textarea")
    evidence = Evidence(responses=[ResponseEntry(f"{BASE}/contact", 500, "POST", "document")])
    llm = ScriptedProvider([])
    found = await ValidationDetector().on_step(
        ctx(evidence, after=snapshot(), judge=Judge(llm), inputs=(message,))
    )
    assert len(found) == 1
    bug = found[0]
    assert bug.severity is Severity.HIGH
    assert bug.title == "Submitting long input in 'Message' causes HTTP 500 from POST /contact"
    assert bug.signature == "message|long"
    assert bug.evidence["request_url"] == f"{BASE}/contact"
    assert bug.location == f"{BASE}/signup"
    assert llm.requests == []


async def test_validation_reports_a_js_error_after_an_edge_case() -> None:
    quantity = TypedInput("e-000005", "Quantity", "-1", "negative", "cart", "number")
    evidence = Evidence(page_errors=["RangeError: bad quantity"])
    found = await ValidationDetector().on_step(ctx(evidence, inputs=(quantity,)))
    assert "causes a JavaScript error" in found[0].title
    assert "request_url" not in found[0].evidence


async def test_validation_asks_the_logic_judge_and_blames_the_named_field() -> None:
    llm = ScriptedProvider([judged(item("Invalid email accepted", severity="low", confidence=0.8))])
    evidence = Evidence(responses=[ResponseEntry(f"{BASE}/signup", 200, "POST", "document")])
    found = await ValidationDetector().on_step(
        ctx(evidence, after=snapshot(f"{BASE}/signup"), judge=Judge(llm), inputs=(NAME, EMAIL))
    )
    assert len(found) == 1
    bug = found[0]
    assert bug.category is BugCategory.VALIDATION
    assert bug.severity is Severity.MEDIUM  # clearly invalid input: never below medium
    assert bug.signature == "email|invalid-email"
    assert bug.confidence == 0.8
    assert "200" in llm.requests[0].messages[0].text


async def test_validation_severity_floor_is_low_for_softer_edge_cases() -> None:
    quote = TypedInput("e-000006", "Search", "it's", "quote", "search", "search")
    llm = ScriptedProvider([judged(item("Quote handled oddly", severity="low"))])
    found = await ValidationDetector().on_step(
        ctx(after=snapshot(), judge=Judge(llm), inputs=(quote,))
    )
    assert found[0].severity is Severity.LOW


@pytest.mark.parametrize(
    "kwargs",
    [{"judge": None}, {"judges_allowed": False}, {"after": None}],
)
async def test_validation_without_a_judge_only_reports_crashes(kwargs: dict[str, Any]) -> None:
    llm = ScriptedProvider([judged(item())])
    options: dict[str, Any] = {"after": snapshot(), "judge": Judge(llm), "inputs": (EMAIL,)}
    assert await ValidationDetector().on_step(ctx(**(options | kwargs))) == []
    assert llm.requests == []


async def test_timeout_names_the_page_that_did_not_load() -> None:
    from bughunter_agent.models import Action, ClickAction, NavigateAction

    link = Element(id="e-000007", role="link", tag="a", label="Orders", href="/account/orders")
    cases: list[tuple[Action | None, Element | None, str]] = [
        (NavigateAction(url="/deals", reasoning="r"), None, f"{BASE}/deals"),
        (ClickAction(element_id="e-000007", reasoning="r"), link, f"{BASE}/account/orders"),
        (None, None, f"{BASE}/"),
    ]
    for action, target, expected in cases:
        context = ctx(Evidence(navigation_timeout=True), after=snapshot(f"{BASE}/"))
        context.action, context.target = action, target
        found = await PerformanceDetector().on_step(context)
        assert found[0].url == expected


def test_page_key_changes_when_a_message_appears() -> None:
    plain, with_message = snapshot(messages=()), snapshot(messages=("Thanks!",))
    assert plain.page_key != with_message.page_key
    assert snapshot().page_key == snapshot().page_key


# --------------------------------------------------------------------------- layout


def laid_out(*issues: LayoutIssue, url: str = f"{BASE}/products/2") -> Snapshot:
    base = snapshot(url)
    return Snapshot(base.observation, base.screenshot, list(issues))


LAYOUT_CASES = [
    (
        LayoutIssue("broken-image", "div.product > img", "Walnut board", {"src": f"{BASE}/x.jpg"}),
        Severity.MEDIUM,
        "Broken image: Walnut board",
        "could not be loaded",
    ),
    (
        LayoutIssue("broken-image", "img", "", {"src": f"{BASE}/img/x.jpg"}),
        Severity.MEDIUM,
        "Broken image: /img/x.jpg",
        "x.jpg",
    ),
    (
        LayoutIssue("overlap", "h1|p", "'Title' and 'Subtitle'", {"overlap": 0.88}),
        Severity.MEDIUM,
        "Text overlaps other text: 'Title' and 'Subtitle'",
        "88% of the smaller text",
    ),
    (
        LayoutIssue("clipped", "h3.card-title", "Long name", {"needed_px": 300, "shown_px": 120}),
        Severity.LOW,
        "Text is cut off: 'Long name'",
        "needs 300 px but shows 120 px",
    ),
    (
        LayoutIssue("invisible-text", "button.btn", "Place order", {"contrast": 1.09}),
        Severity.HIGH,
        "Text is not readable (contrast 1.09:1): 'Place order'",
        "at least 4.5:1",
    ),
    (LayoutIssue("wobble", "div", "x", {}), Severity.LOW, "Layout problem (wobble): x", "wobble"),
]


@pytest.mark.parametrize(("issue", "severity", "title", "described"), LAYOUT_CASES)
async def test_layout_findings(
    issue: LayoutIssue, severity: Severity, title: str, described: str
) -> None:
    found = await LayoutDetector().on_step(ctx(after=laid_out(issue)))
    assert len(found) == 1
    bug = found[0]
    assert (bug.severity, bug.title) == (severity, title)
    assert described in bug.description
    assert bug.category is BugCategory.VISUAL
    assert bug.signature == f"{issue.kind}|{issue.selector}"
    assert bug.evidence["selector"] == issue.selector
    assert bug.url == f"{BASE}/products/2"


async def test_layout_detector_reports_each_page_state_once() -> None:
    detector = LayoutDetector()
    issue = LAYOUT_CASES[0][0]
    assert len(await detector.on_step(ctx(after=laid_out(issue)))) == 1
    assert await detector.on_step(ctx(after=laid_out(issue))) == []
    assert await detector.on_step(ctx(after=laid_out())) == []
    assert await detector.on_step(ctx()) == []  # no page after the action


def test_visual_category_runs_layout_checks_first() -> None:
    assert [type(d) for d in detectors.build(["visual"])] == [LayoutDetector, VisualDetector]


async def test_judges_can_be_switched_off_separately() -> None:
    llm = ScriptedProvider(then=judged(item()))
    visual_off = ctx(after=snapshot(), judge=Judge(llm))
    visual_off.visual_judge = False
    assert await VisualDetector().on_step(visual_off) == []
    logic_off = ctx(after=snapshot(), judge=Judge(llm), inputs=(EMAIL,))
    logic_off.logic_judge = False
    assert await ValidationDetector().on_step(logic_off) == []
    assert llm.requests == []


# ------------------------------------------------- validation: the page's answer beats the judge

FULL_NAME = TypedInput("e-000010", "Full name", "", "empty", "form-2", "text")
QUANTITY = TypedInput("e-000011", "Quantity", "-1", "negative", "form-2", "number")


def form_page(*fields: tuple[TypedInput, str | None], messages: tuple[str, ...] = ()) -> Snapshot:
    """The form page after a submission: each field with its browser validation message."""
    observation = Observation(
        step=2,
        url=f"{BASE}/checkout",
        title="Checkout",
        viewport=Viewport(width=1280, height=800, scroll_y=0, page_height=800),
        elements=[
            Element(
                id=inp.element_id,
                role="textbox",
                tag="input",
                label=inp.label,
                invalid=invalid,
                form_id=inp.form_id,
            )
            for inp, invalid in fields
        ],
        messages=list(messages),
    )
    return Snapshot(observation, b"jpeg")


@pytest.mark.parametrize(
    ("message", "label", "expected"),
    [
        ("Please enter your name.", "Full name", True),
        ("Passwords do not match", "Confirm password", True),
        ("Please enter a valid email address.", "Email address", True),
        ("Please enter a delivery address.", "Email address", False),  # 'address' is generic
        ("Please enter your name.", "Quantity", False),
        ("Thanks!", "Name", False),
    ],
)
def test_a_message_names_a_field(message: str, label: str, expected: bool) -> None:
    assert names_field(message, label) is expected


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        (form_page((QUANTITY, "Value must be greater than or equal to 1.")), "browser blocked"),
        (form_page((QUANTITY, None), messages=("Quantity must be at least 1",)), "page shows"),
        (form_page((QUANTITY, None), messages=("Quantity updated to -1",)), None),  # no error cue
        (form_page((QUANTITY, None), messages=("Please enter your name.",)), None),  # other field
        (form_page(messages=("Quantity must be at least 1",)), None),  # the form is gone
    ],
)
def test_rejection(after: Snapshot, expected: str | None) -> None:
    reason = rejection(QUANTITY, after)
    assert reason is None if expected is None else expected in (reason or "")


def test_rejection_finds_a_field_by_label_when_its_id_changed() -> None:
    moved = TypedInput("e-0000ff", "Quantity", "-1", "negative", "form-2", "number")
    after = form_page((QUANTITY, "Value must be greater than or equal to 1."))
    assert rejection(moved, after) is not None


async def test_the_judge_is_not_asked_when_the_page_rejected_every_edge_case() -> None:
    # the buggy shop's checkout: "Empty Full Name Field" was reported against this page
    llm = ScriptedProvider([judged(item("Empty Full Name Field"))])
    after = form_page((FULL_NAME, None), messages=("Please enter your name.",))
    found = await ValidationDetector().on_step(
        ctx(after=after, judge=Judge(llm), inputs=(FULL_NAME,))
    )
    assert found == []
    assert llm.requests == []


async def test_the_judge_is_not_asked_when_the_browser_blocked_the_form() -> None:
    # the clean shop's quantity field (min=1): "Negative Quantity Input" was reported
    llm = ScriptedProvider([judged(item("Negative Quantity Input"))])
    after = form_page((QUANTITY, "Value must be greater than or equal to 1."))
    found = await ValidationDetector().on_step(
        ctx(after=after, judge=Judge(llm), inputs=(QUANTITY,))
    )
    assert found == []
    assert llm.requests == []


async def test_a_claim_about_a_rejected_field_is_dropped_and_the_others_kept() -> None:
    email = TypedInput("e-000012", "Email", "not-an-email", "invalid-email", "form-2", "email")
    llm = ScriptedProvider(
        [judged(item("Empty Full name accepted"), item("Invalid Email accepted"))]
    )
    after = form_page((FULL_NAME, None), (email, None), messages=("Please enter your name.",))
    found = await ValidationDetector().on_step(
        ctx(after=after, judge=Judge(llm), inputs=(FULL_NAME, email))
    )
    assert [b.signature for b in found] == ["email|invalid-email"]
    assert len(llm.requests) == 1


async def test_a_crash_is_reported_even_when_the_page_shows_errors() -> None:
    evidence = Evidence(responses=[ResponseEntry(f"{BASE}/checkout", 500, "POST", "document")])
    after = form_page((FULL_NAME, None), messages=("Please enter your name.",))
    found = await ValidationDetector().on_step(ctx(evidence, after=after, inputs=(FULL_NAME,)))
    assert "HTTP 500" in found[0].title


async def test_the_judge_limits_its_answers_and_survives_a_cut_off_one() -> None:
    llm = ScriptedProvider(['{"findings": [{"title": "Overlap", "description": "' + "x" * 3000])
    judge = Judge(llm)
    found = await VisualDetector().on_step(ctx(after=snapshot(), judge=judge))
    assert found == []
    assert judge.stats.invalid_outputs == 1
    assert llm.requests[0].max_output_tokens == judge_module.MAX_OUTPUT_TOKENS


async def test_a_looping_judge_answer_counts_as_invalid_with_no_findings() -> None:
    llm = ScriptedProvider([DegenerateOutputError("token repeat limit reached")])
    judge = Judge(llm)
    found = await VisualDetector().on_step(ctx(after=snapshot(), judge=judge))
    assert found == []
    assert judge.stats.invalid_outputs == 1
