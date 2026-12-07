"""Fingerprints, deduplication, reproduction steps (FR-24..26) and input classification."""

from datetime import UTC, datetime

import pytest

from bughunter_agent.bugs import (
    MAX_REPRO_STEPS,
    BugTracker,
    drop_shadowed_network_findings,
    fingerprint,
    normalise_message,
    normalise_path,
    repro_sentence,
    reproduction_steps,
    title_signature,
)
from bughunter_agent.inputs import TypedInput, classify
from bughunter_agent.models import (
    Action,
    BackAction,
    BugCategory,
    ClickAction,
    Element,
    Finding,
    FinishAction,
    NavigateAction,
    ScrollAction,
    SelectAction,
    Severity,
    StepOutcome,
    StepRecord,
    TypeAction,
)

BASE = "http://shop.test"


def finding(
    category: BugCategory = BugCategory.CONSOLE,
    url: str = f"{BASE}/products/7",
    signature: str = "boom",
    **extra: object,
) -> Finding:
    data: dict[str, object] = {
        "category": category,
        "severity": Severity.MEDIUM,
        "title": "Something broke",
        "description": "It broke.",
        "url": url,
        "signature": signature,
        "detector": "test",
    }
    data.update(extra)
    return Finding.model_validate(data)


def step(
    index: int,
    action: Action,
    outcome: StepOutcome = StepOutcome.SUCCESS,
    label: str | None = None,
) -> StepRecord:
    return StepRecord(
        index=index,
        url_before=BASE,
        url_after=BASE,
        action=action,
        target_label=label,
        outcome=outcome,
        duration_ms=10,
        started_at=datetime.now(UTC),
    )


R = "Because."


# --------------------------------------------------------------------------- normalising


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (f"{BASE}/products/7", "/products/:id"),
        (f"{BASE}/products/7/reviews", "/products/:id/reviews"),
        (f"{BASE}/orders/0f8fad5b-d9cb-469f-a165-70867728950e", "/orders/:id"),
        (f"{BASE}/files/abcdef0123456789abcd", "/files/:id"),
        (f"{BASE}/search?q=x#top", "/search"),
        (BASE, "/"),
        (f"{BASE}/v2/items", "/v2/items"),  # 'v2' is not a bare number
    ],
)
def test_normalise_path(url: str, expected: str) -> None:
    assert normalise_path(url) == expected


def test_normalise_message_ignores_urls_and_numbers() -> None:
    a = normalise_message("TypeError at http://shop.test/app.js:12:5 (line 12)")
    b = normalise_message("TypeError at http://shop.test/app.js:40:1 (line 40)")
    assert a == b == "typeerror at <url> (line #)"


def test_title_signature_drops_stop_words_and_case() -> None:
    assert title_signature("The heading OVERLAPS the subtitle on the page") == (
        "heading overlaps subtitle"
    )
    assert title_signature("Heading overlaps subtitle") == "heading overlaps subtitle"


def test_fingerprint_is_stable_and_groups_ids() -> None:
    assert fingerprint(finding(url=f"{BASE}/products/7")) == fingerprint(
        finding(url=f"{BASE}/products/9?ref=x")
    )
    assert len(fingerprint(finding())) == 40


@pytest.mark.parametrize(
    "other",
    [
        {"category": BugCategory.NETWORK},
        {"url": f"{BASE}/cart"},
        {"signature": "different"},
    ],
)
def test_fingerprint_changes_with_category_path_or_signature(other: dict[str, object]) -> None:
    assert fingerprint(finding()) != fingerprint(finding(**other))  # type: ignore[arg-type]


def test_fingerprint_prefers_location_over_page_url() -> None:
    """One broken request seen from two pages is one bug."""
    a = finding(url=f"{BASE}/a", location=f"{BASE}/api/x")
    b = finding(url=f"{BASE}/b", location=f"{BASE}/api/x")
    assert fingerprint(a) == fingerprint(b)


# --------------------------------------------------------------------------- reproduction


@pytest.mark.parametrize(
    ("action", "label", "expected"),
    [
        (ClickAction(element_id="e-000001", reasoning=R), "Add to cart", "Click 'Add to cart'"),
        (ClickAction(element_id="e-000001", reasoning=R), None, "Click the element"),
        (
            TypeAction(element_id="e-000001", text="-3", submit=True, reasoning=R),
            "Quantity",
            "Type '-3' into 'Quantity' and submit the form",
        ),
        (
            SelectAction(element_id="e-000001", option="Blue", reasoning=R),
            "Colour",
            "Select 'Blue' in 'Colour'",
        ),
        (NavigateAction(url=f"{BASE}/deals", reasoning=R), None, f"Open {BASE}/deals"),
        (BackAction(reasoning=R), None, "Go back"),
        (ScrollAction(direction="down", reasoning=R), None, "Scroll down"),
        (FinishAction(reasoning=R), None, None),
        (None, None, None),
    ],
)
def test_repro_sentence(action: Action | None, label: str | None, expected: str | None) -> None:
    assert repro_sentence(action, label) == expected


def test_repro_sentence_shortens_long_text() -> None:
    action = TypeAction(element_id="e-000001", text="x" * 5000, reasoning=R)
    sentence = repro_sentence(action, "Message")
    assert sentence is not None
    assert "(5000 characters)" in sentence
    assert len(sentence) < 120


def test_reproduction_steps_use_successful_steps_and_restart_on_navigation() -> None:
    history = [
        step(1, NavigateAction(url=BASE, reasoning=R)),
        step(2, ClickAction(element_id="e-000001", reasoning=R), label="Deals"),
        step(3, NavigateAction(url=f"{BASE}/cart", reasoning=R)),
        step(4, ClickAction(element_id="e-000002", reasoning=R), StepOutcome.FAILED, "Gone"),
        step(5, ClickAction(element_id="e-000003", reasoning=R), StepOutcome.BLOCKED, "Log out"),
        step(6, TypeAction(element_id="e-000004", text="-1", reasoning=R), label="Quantity"),
    ]
    assert reproduction_steps(history, BASE) == [
        f"1. Open {BASE}/cart",
        "2. Type '-1' into 'Quantity'",
    ]


def test_reproduction_steps_start_at_the_base_url() -> None:
    history = [step(1, ClickAction(element_id="e-000001", reasoning=R), label="Deals")]
    assert reproduction_steps(history, BASE) == [f"1. Open {BASE}", "2. Click 'Deals'"]
    assert reproduction_steps([], BASE) == [f"1. Open {BASE}"]


def test_reproduction_steps_are_capped() -> None:
    history = [step(1, NavigateAction(url=BASE, reasoning=R))] + [
        step(i, ScrollAction(direction="down", reasoning=R)) for i in range(2, 40)
    ]
    steps = reproduction_steps(history, BASE)
    assert len(steps) == MAX_REPRO_STEPS
    assert steps[0] == f"1. Open {BASE}"
    assert steps[1] == "2. …"


# --------------------------------------------------------------------------- dedup


def test_validation_finding_shadows_network_finding_for_the_same_request() -> None:
    api = f"{BASE}/contact"
    network = finding(BugCategory.NETWORK, evidence={"request_url": api})
    other_network = finding(BugCategory.NETWORK, evidence={"request_url": f"{BASE}/x"})
    validation = finding(BugCategory.VALIDATION, evidence={"request_url": api})
    kept = drop_shadowed_network_findings([network, other_network, validation])
    assert kept == [other_network, validation]


def test_tracker_deduplicates_and_counts_occurrences() -> None:
    tracker = BugTracker(BASE)
    history = [step(1, ClickAction(element_id="e-000001", reasoning=R), label="Deals")]
    first = tracker.add([finding()], step=1, history=history, screenshot=b"jpg")
    again = tracker.add(
        [finding(url=f"{BASE}/products/8"), finding(signature="other")],
        step=2,
        history=history,
        screenshot=None,
    )
    assert [new for _, new in first] == [True]
    assert [new for _, new in again] == [False, True]
    bug = first[0][0]
    assert bug.occurrences == 2
    assert bug.first_step == 1
    assert bug.screenshot == b"jpg"
    assert bug.reproduction_steps == [f"1. Open {BASE}", "2. Click 'Deals'"]
    assert len(tracker.bugs) == 2
    assert tracker.titles == ["Something broke", "Something broke"]


# --------------------------------------------------------------------------- inputs


def element(
    label: str = "", kind: str | None = "text", role: str = "textbox", form: str = "f1"
) -> Element:
    return Element(id="e-00000a", role=role, tag="input", label=label, type=kind, form_id=form)


@pytest.mark.parametrize(
    ("value", "el", "expected"),
    [
        ("", element("Name"), "empty"),
        ("   ", element("Name"), "whitespace"),
        ("x" * 1000, element("Message"), "long"),
        ("<script>alert(1)</script>", element("Name"), "script-like"),
        ("javascript:void(0)", element("Website"), "script-like"),
        ("' OR '1'='1", element("Name"), "sql-like"),
        ("x'; DROP TABLE users", element("Name"), "sql-like"),
        ("not-an-email", element("Email", "email"), "invalid-email"),
        ("ann@example.com", element("Email", "email"), "valid"),
        ("ann@example", element("E-mail address", "text"), "invalid-email"),
        ("abc", element("Quantity", "number", "spinbutton"), "non-numeric"),
        ("-3", element("Quantity", "number", "spinbutton"), "negative"),
        ("0", element("Qty"), "zero"),
        ("1.5", element("Amount"), "decimal"),
        ("99999999999", element("Quantity", "number"), "huge-number"),
        ("1e309", element("Quantity", "number"), "huge-number"),
        ("3", element("Quantity", "number"), "valid"),
        ("it's", element("Search"), "quote"),
        ("Zoë", element("Name"), "unicode"),
        ("hello", element("Name"), "valid"),
        # Hints are whole words: "age" in "Message", "count" in "Account" are not numbers.
        ("Where is my order?", element("Message (up to 500 characters)"), "valid"),
        ("ann", element("Account name"), "valid"),
        ("abc", element("Your age"), "non-numeric"),
    ],
)
def test_classify(value: str, el: Element, expected: str) -> None:
    assert classify(value, el) == expected


def typed(value: str, form: str = "f1") -> TypedInput:
    return TypedInput("e-00000b", "Password", value, "valid", form, "password")


def test_classify_password_confirmation() -> None:
    confirm = element("Confirm password", "password")
    assert classify("secret2", confirm, [typed("secret1")]) == "mismatch"
    assert classify("secret1", confirm, [typed("secret1")]) == "valid"
    assert classify("secret2", confirm, [typed("secret1", form="other")]) == "valid"
    assert classify("secret2", confirm, None) == "valid"


def test_typed_input_edge_case_flag() -> None:
    assert not typed("x").is_edge_case
    assert TypedInput("e-00000b", "Qty", "-1", "negative", None, "number").is_edge_case
