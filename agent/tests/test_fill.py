"""The 'fill' action, real form submission and the coverage lists (ADR 0020, prompt v2).

Unit checks of each part, then the agent loop on the demo shop with scripted LLMs: a whole
form filled in one step reaches the planted bugs a field-by-field tour never did."""

import json

import pytest

from bughunter_agent.actions import parse_action
from bughunter_agent.browser.executor import execute
from bughunter_agent.browser.observe import observe
from bughunter_agent.browser.session import BrowserSession
from bughunter_agent.bugs import repro_sentence
from bughunter_agent.detectors.validation import ValidationDetector
from bughunter_agent.guardrails import Guard
from bughunter_agent.inputs import TypedInput
from bughunter_agent.judge import Judge
from bughunter_agent.llm.base import LLMRequest
from bughunter_agent.llm.fake import ScriptedProvider
from bughunter_agent.models import (
    BugCategory,
    Element,
    FieldValue,
    FillAction,
    Form,
    Observation,
    RunStatus,
    StepOutcome,
    TypeAction,
    Viewport,
)
from bughunter_agent.planner import LONG_TEXT, action_key, expand_placeholders
from bughunter_agent.prompts import describe_action, step_prompt
from tests.helpers import Move
from tests.test_detectors import ctx, item, judged, snapshot
from tests.test_loop import NO_FINDINGS, agent, titles, tour

BASE = "http://shop.test"
R = "test"

NAME, EMAIL, MSG, BOX, SIZE, LOOSE, CARD = (
    "e-000001",
    "e-000002",
    "e-000003",
    "e-000004",
    "e-000005",
    "e-000006",
    "e-000007",
)


def form_page(url: str = BASE + "/contact") -> Observation:
    return Observation(
        step=1,
        url=url,
        title="Contact",
        viewport=Viewport(width=1280, height=800, scroll_y=0, page_height=800),
        elements=[
            Element(id=NAME, role="textbox", tag="input", label="Name", form_id="f1"),
            Element(
                id=EMAIL, role="textbox", tag="input", type="email", label="Email", form_id="f1"
            ),
            Element(id=MSG, role="textbox", tag="textarea", label="Message", form_id="f1"),
            Element(
                id=BOX, role="checkbox", tag="input", type="checkbox", label="News", form_id="f1"
            ),
            Element(
                id=SIZE,
                role="combobox",
                tag="select",
                label="Size",
                options=["S", "M"],
                form_id="f1",
            ),
            Element(id=LOOSE, role="textbox", tag="input", label="Coupon code"),
            Element(id=CARD, role="textbox", tag="input", label="Card number", form_id="pay"),
            Element(id="e-000008", role="button", tag="button", label="Send", form_id="f1"),
            Element(
                id="e-000009", role="button", tag="button", label="Off", form_id="f1", disabled=True
            ),
        ],
        forms=[
            Form(id="f1", name="Contact", field_ids=[NAME, EMAIL, MSG, BOX, SIZE]),
            Form(id="pay", name="Payment", field_ids=[CARD], is_payment=True),
        ],
    )


def fill(*fields: tuple[str, str], submit: bool = True) -> FillAction:
    return FillAction(
        fields=[FieldValue(element_id=i, value=v) for i, v in fields], submit=submit, reasoning=R
    )


def reply(*fields: tuple[str, str], submit: bool = True) -> str:
    return json.dumps(
        {
            "type": "fill",
            "fields": [{"element_id": i, "value": v} for i, v in fields],
            "submit": submit,
            "reasoning": R,
        }
    )


# --------------------------------------------------------------------------- parsing


def test_a_valid_fill_is_accepted() -> None:
    result = parse_action(
        reply((NAME, "Ada"), (MSG, "Hi"), (BOX, "TRUE"), (SIZE, "M")), form_page(), BASE
    )
    assert result.errors == []
    assert isinstance(result.action, FillAction)
    assert result.action.submit is True


@pytest.mark.parametrize(
    ("fields", "submit", "error"),
    [
        (((NAME, "a"), ("e-0000ff", "b")), True, "e-0000ff is not in the current observation"),
        (((NAME, "a"), (NAME, "b")), True, "appears twice"),
        ((("e-000009", "x"),), True, "('Off') is disabled"),
        (((SIZE, "XL"),), True, "'XL' is not one of ['S', 'M']"),
        (((BOX, "yes"),), True, 'use "true" or "false"'),
        ((("e-000008", "x"),), True, "('Send') is not a form field"),
        (((NAME, "a"), (CARD, "4242")), True, "must belong to the same form"),
        (((LOOSE, "SAVE10"),), True, "not in a form, so 'fill' cannot submit"),
    ],
)
def test_fill_errors_are_specific(
    fields: tuple[tuple[str, str], ...], submit: bool, error: str
) -> None:
    result = parse_action(reply(*fields, submit=submit), form_page(), BASE)
    assert result.action is None
    assert any(error in e for e in result.errors), result.errors


def test_loose_fields_may_be_filled_without_submitting() -> None:
    assert parse_action(reply((LOOSE, "SAVE10"), submit=False), form_page(), BASE).errors == []


@pytest.mark.parametrize(
    "data",
    [
        {"type": "fill", "fields": [], "reasoning": R},
        {"type": "fill", "reasoning": R},
        {"type": "fill", "fields": [{"element_id": NAME}], "reasoning": R},
        {"type": "fill", "fields": [{"element_id": NAME, "value": "a", "x": 1}], "reasoning": R},
    ],
)
def test_malformed_fill_is_refused_by_the_schema(data: dict[str, object]) -> None:
    assert parse_action(json.dumps(data), form_page(), BASE).errors


# --------------------------------------------------------------------------- guard and planner


def test_guard_checks_every_field() -> None:
    guard = Guard(BASE)
    assert guard.check(fill((NAME, "Ada"), (MSG, "Hi")), form_page()) is None
    assert "payment form" in (guard.check(fill((CARD, "4242")), form_page()) or "")
    # The saved password may not be typed when no login is saved (ADR 0017).
    assert guard.check(fill((NAME, "{{password}}")), form_page()) is not None


def test_long_text_is_expanded_in_fill_fields() -> None:
    action = expand_placeholders(fill((NAME, "Ada"), (MSG, LONG_TEXT)))
    assert isinstance(action, FillAction)
    assert action.fields[0].value == "Ada"
    assert len(action.fields[1].value) == 5000
    unchanged = fill((NAME, "Ada"))
    assert expand_placeholders(unchanged) is unchanged


def test_fills_with_the_same_kinds_of_values_count_as_the_same_action() -> None:
    page, obs = BASE + "/contact", form_page()
    a = action_key(fill((NAME, "Ada"), (EMAIL, "ada@example.com")), page, obs)
    b = action_key(fill((EMAIL, "bob@example.com"), (NAME, "Bob")), page, obs)
    edge = action_key(fill((NAME, "Ada"), (EMAIL, "not-an-email")), page, obs)
    unsent = action_key(fill((NAME, "Ada"), (EMAIL, "ada@example.com"), submit=False), page, obs)
    assert a == b
    assert len({a, edge, unsent}) == 3


# --------------------------------------------------------------------------- wording


def test_reproduction_and_history_sentences() -> None:
    action = fill((NAME, "Ada"), (EMAIL, "ada@example.com"), (MSG, "x" * 600))
    labels = ["Name", "Email", "Message"]
    assert repro_sentence(action, "Contact", labels) == (
        "Fill in 'Name' with 'Ada', 'Email' with 'ada@example.com' and "
        f"'Message' with '{'x' * 40}… (600 characters)', then submit the form"
    )
    assert repro_sentence(fill((NAME, "Ada"), submit=False), None, None) == (
        "Fill in 'a field' with 'Ada'"
    )
    assert repro_sentence(
        TypeAction(element_id=MSG, text="Hi", submit=True, reasoning=R), "Message"
    ) == ("Type 'Hi' into 'Message' and submit the form")
    assert describe_action(fill((NAME, "Ada"), (BOX, "true")), "Contact", ["Name"]) == (
        f'fill Name="Ada", {BOX}="true" and submit'
    )
    assert describe_action(fill((NAME, "Ada"), submit=False)).endswith("(not submitted)")


def test_step_prompt_lists_unvisited_pages_and_untested_forms() -> None:
    def prompt(**extra: object) -> str:
        return step_prompt(
            form_page(),
            max_steps=30,
            seconds_left=100,
            history=[],
            visited=[BASE + "/"],
            bug_titles=[],
            **extra,  # type: ignore[arg-type]
        )

    text = prompt(
        frontier=[BASE + "/products/3", BASE + "/cart"],
        untested_forms=["Contact (/contact)"],
    )
    assert "/products/3, /cart" in text
    assert "Contact (/contact)" in text
    assert prompt().count("(none)") >= 2


# --------------------------------------------------------------------------- judge limits


@pytest.mark.parametrize(
    "title",
    ["Reflected XSS in search", "Possible SQL injection", "Cross-site scripting via name"],
)
async def test_the_judge_may_not_claim_injection(title: str) -> None:
    email = TypedInput("e-000002", "Email", "not-an-email", "invalid-email", "signup", "email")
    llm = ScriptedProvider([judged(item(title, confidence=0.9))])
    found = await ValidationDetector().on_step(
        ctx(after=snapshot(f"{BASE}/signup"), judge=Judge(llm), inputs=(email,))
    )
    assert found == []
    assert len(llm.requests) == 1


async def test_script_like_inputs_are_not_judged_as_logic_bugs() -> None:
    script = TypedInput("e-000003", "Name", "<script>x</script>", "script-like", "signup", "text")
    llm = ScriptedProvider([judged(item("Name accepts markup", confidence=0.9))])
    found = await ValidationDetector().on_step(
        ctx(after=snapshot(f"{BASE}/signup"), judge=Judge(llm), inputs=(script,))
    )
    assert found == []


# --------------------------------------------------------------------------- real browser


async def test_fill_sets_every_kind_of_field_and_submits(
    clean_session: BrowserSession, clean_shop: str
) -> None:
    page = clean_session.page
    await page.goto(clean_shop + "/")
    await page.set_content(
        "<form action='/search'><input aria-label='Q' name='q'>"
        "<textarea aria-label='Notes' name='n'></textarea>"
        "<select aria-label='Size' name='s'><option>S</option><option>M</option></select>"
        "<input type='checkbox' aria-label='Gift' name='g'>"
        "<button type='submit'>Go</button></form>"
    )
    obs = (await observe(page, 0)).observation
    ids = {e.label: e.id for e in obs.elements}
    action = fill(
        (ids["Q"], "walnut"), (ids["Notes"], "line"), (ids["Size"], "M"), (ids["Gift"], "true")
    )
    assert (await execute(clean_session, action, 0)).outcome is StepOutcome.SUCCESS
    assert page.url.startswith(clean_shop + "/search?q=walnut&n=line&s=M&g=on")


async def test_fill_without_submit_leaves_the_page(clean_session: BrowserSession) -> None:
    page = clean_session.page
    await page.set_content("<input aria-label='Coupon'><input aria-label='Gift' type='checkbox'>")
    obs = (await observe(page, 0)).observation
    ids = {e.label: e.id for e in obs.elements}
    action = fill((ids["Coupon"], "SAVE10"), (ids["Gift"], "true"), submit=False)
    assert (await execute(clean_session, action, 0)).outcome is StepOutcome.SUCCESS
    assert await page.input_value("input") == "SAVE10"
    assert await page.is_checked("input[type=checkbox]")


async def test_typing_into_a_textarea_and_submitting_sends_the_form(
    clean_session: BrowserSession, clean_shop: str
) -> None:
    """Enter in a textarea only adds a line; the form's button must be used (phase 8 bug)."""
    page = clean_session.page
    await page.goto(clean_shop + "/contact")
    await page.fill("#name", "Ada")
    await page.fill("#email", "ada@example.com")
    obs = (await observe(page, 0)).observation
    message = next(e for e in obs.elements if e.tag == "textarea")
    action = TypeAction(element_id=message.id, text="Hello", submit=True, reasoning=R)
    assert (await execute(clean_session, action, 0)).outcome is StepOutcome.SUCCESS
    await page.wait_for_load_state("load")
    assert "Contact us" not in (await page.text_content("main") or "")


async def test_a_field_outside_any_form_is_submitted_with_enter(
    clean_session: BrowserSession,
) -> None:
    page = clean_session.page
    await page.set_content(
        "<input aria-label='Q' onkeydown=\"if(event.key==='Enter')document.title='sent'\">"
    )
    obs = (await observe(page, 0)).observation
    action = TypeAction(element_id=obs.elements[0].id, text="x", submit=True, reasoning=R)
    assert (await execute(clean_session, action, 0)).outcome is StepOutcome.SUCCESS
    assert await page.title() == "sent"


# --------------------------------------------------------------------------- the loop


CONTACT: tuple[Move, ...] = (
    ("go", "/contact"),
    ("fill", [("Name", "Ada"), ("Email", "ada@example.com"), ("Message", "Hello")], True),
)


async def test_one_fill_of_the_contact_form_finds_the_chat_widget_error(shop: str) -> None:
    """CON-4 (holdout): never found before phase 8, because the form was never sent."""
    result = await agent(shop, tour(*CONTACT)).run()
    assert result.status is RunStatus.COMPLETED, result.message
    bug = next(b for b in result.bugs if "Chat widget" in b.title)
    assert bug.category is BugCategory.CONSOLE
    assert bug.reproduction_steps[-1] == (
        "2. Fill in 'Name' with 'Ada', 'Email' with 'ada@example.com' and "
        "'Message (up to 500 characters)' with 'Hello', then submit the form"
    )
    fill_step = result.steps[2]
    assert fill_step.field_labels == ["Name", "Email", "Message (up to 500 characters)"]


async def test_a_long_message_crashes_the_buggy_contact_form(shop: str) -> None:
    """VAL-3: the planner's LONG_TEXT placeholder becomes 5000 characters."""
    result = await agent(
        shop,
        tour(
            ("go", "/contact"),
            ("fill", [("Name", "Ada"), ("Email", "ada@example.com"), ("Message", LONG_TEXT)], True),
        ),
    ).run()
    crash = [b for b in result.bugs if b.category is BugCategory.VALIDATION]
    assert crash, titles(result)
    assert "HTTP 500" in crash[0].title
    assert crash[0].evidence["field"] == "Message (up to 500 characters)"


async def test_mismatched_passwords_in_one_fill_are_judged(shop: str) -> None:
    """VAL-4: one edge case (the confirmation), every other field valid."""
    mismatch = judged(
        item("Sign-up accepts passwords that do not match", severity="medium", confidence=0.9)
        | {"description": "Account created although Confirm password differs."}
    )

    def judge(request: LLMRequest) -> str:
        return mismatch if request.purpose == "logic" else NO_FINDINGS

    judge_llm = ScriptedProvider(then=judge)
    result = await agent(
        shop,
        tour(
            ("go", "/signup"),
            (
                "fill",
                [
                    ("Name", "Ada"),
                    ("Email", "ada@example.com"),
                    ("Password (at least 8 characters)", "correct-horse-1"),
                    ("Confirm password", "different-pass-2"),
                ],
                True,
            ),
        ),
        judge_llm=judge_llm,
        logic_judge=True,
    ).run()
    assert "Sign-up accepts passwords that do not match" in titles(result, BugCategory.VALIDATION)


async def test_the_clean_contact_form_gives_no_bugs(clean_shop: str) -> None:
    result = await agent(clean_shop, tour(*CONTACT)).run()
    assert result.status is RunStatus.COMPLETED, result.message
    assert result.bugs == []
    assert [s.outcome for s in result.steps] == [StepOutcome.SUCCESS] * 3


async def test_the_planner_is_told_about_unvisited_pages_and_untested_forms(shop: str) -> None:
    message = ("Message (up to 500 characters)", "Where is my order?")
    valid = [("Name", "Ada"), ("Email", "ada@example.com"), message]
    edge = [("Name", "O'Brien"), ("Email", "ada@example.com"), message]  # the browser lets it by
    llm = tour(
        ("go", "/about"),
        ("go", "/contact"),
        ("fill", valid, True),
        ("back",),
        ("fill", edge, True),
        ("go", "/"),
    )
    await agent(shop, llm).run()
    prompts = [r.messages[-1].text for r in llm.requests if r.purpose == "plan"]

    def forms(prompt: str) -> str:
        return prompt.split("Forms not yet tested with an edge case:")[1].splitlines()[0]

    assert "/contact" in prompts[0]  # linked from home, not visited yet
    assert "/contact:" in forms(prompts[2])
    assert "(never sent)" in forms(prompts[2])
    assert "/contact:" in forms(prompts[4])
    assert "(sent only with valid values)" in forms(prompts[4])
    assert "/contact" not in forms(prompts[-1])  # tested with an edge case: done


# --------------------------------------------------------------------------- refused steps


def test_history_shows_why_a_step_did_not_send_anything() -> None:
    from bughunter_agent.models import StepRecord
    from bughunter_agent.prompts import history_line

    record = StepRecord(
        index=3,
        url_before=BASE + "/products/1",
        url_after=BASE + "/products/1",
        action=fill((NAME, "-1")),
        field_labels=["Quantity"],
        outcome=StepOutcome.SUCCESS,
        note="not sent: 'Quantity': the browser blocked the submission: too small",
        duration_ms=5,
    )
    assert history_line(record) == (
        "3. fill Quantity=\"-1\" and submit -> success (not sent: 'Quantity': the browser "
        "blocked the submission: too small), now /products/1"
    )


async def test_a_refused_quantity_is_reported_and_the_cart_flow_is_reachable(shop: str) -> None:
    """CON-3 and VAL-2 need an item in the cart. A quantity the browser refuses sends nothing:
    the step says so and the form stays untested; a valid one opens the cart and its forms."""
    quantity = "Quantity of Linen tea towel set"
    negative = judged(
        item("Cart accepts a negative quantity", severity="high", confidence=0.9)
        | {"description": f"'{quantity}' -3 gave a negative total."}
    )

    def judge(request: LLMRequest) -> str:
        return negative if request.purpose == "logic" else NO_FINDINGS

    llm = tour(
        ("go", "/products/1"),
        ("fill", [("Quantity", "-1")], True),
        ("fill", [("Quantity", "1")], True),
        ("type", "Coupon code", "SAVE10", False),
        ("click", "Apply"),
        ("fill", [(quantity, "-3")], True),
    )
    result = await agent(shop, llm, judge_llm=ScriptedProvider(then=judge), logic_judge=True).run()

    refused, added = result.steps[2], result.steps[3]
    assert refused.note is not None
    assert refused.note.startswith("not sent: 'Quantity': the browser blocked the submission")
    assert added.note is None
    assert added.url_after.endswith("/cart")
    prompts = [r.messages[-1].text for r in llm.requests if r.purpose == "plan"]

    def forms(prompt: str) -> str:
        return prompt.split("Forms not yet tested with an edge case:")[1].splitlines()[0]

    assert "(not sent: 'Quantity'" in prompts[2]
    assert "/products/1: Quantity (never sent)" in forms(prompts[2])  # nothing reached the site
    assert "/products/1: Quantity (sent only with valid values)" in forms(prompts[3])
    assert "/cart: " in forms(prompts[3])  # the cart's forms appear once it has an item

    coupon = [
        b for b in result.bugs if b.url.endswith("/cart") and b.category is BugCategory.CONSOLE
    ]
    assert coupon, titles(result)  # CON-3
    assert "Cart accepts a negative quantity" in titles(result)  # VAL-2


async def test_a_value_the_page_refuses_is_noted_too(clean_shop: str) -> None:
    result = await agent(
        clean_shop,
        tour(
            ("go", "/signup"),
            (
                "fill",
                [
                    ("Name", "Ada"),
                    ("Email", "ada@example.com"),
                    ("Password (at least 8 characters)", "correct-horse-1"),
                    ("Confirm password", "different-pass-2"),
                ],
                True,
            ),
        ),
    ).run()
    note = result.steps[2].note
    assert note is not None
    assert note.startswith("refused: 'Confirm password': the page shows:")
    assert result.bugs == []
