"""Prompts and the planner's validate / repair / fallback behaviour (FR-12, FR-13)."""

import json
from datetime import UTC, datetime

import pytest

from bughunter_agent import prompts
from bughunter_agent.actions import ACTION_ADAPTER, decoding_schema
from bughunter_agent.browser.observe import Snapshot
from bughunter_agent.guardrails import DEFAULT_DENY_LIST, Guard
from bughunter_agent.llm.base import DegenerateOutputError, ProviderChainError
from bughunter_agent.llm.fake import ScriptedProvider
from bughunter_agent.models import (
    BackAction,
    ClickAction,
    Constraints,
    Element,
    FinishAction,
    Form,
    NavigateAction,
    Observation,
    ScrollAction,
    SelectAction,
    StepOutcome,
    StepRecord,
    TypeAction,
    Viewport,
)
from bughunter_agent.planner import MAX_OUTPUT_TOKENS, Decision, Planner
from tests.helpers import examples

BASE = "http://shop.test"
JPEG = b"\xff\xd8\xff\xe0x"


def obs(scroll_y: int = 0, page_height: int = 2000) -> Observation:
    return Observation(
        step=4,
        url=BASE + "/cart",
        title="Cart",
        viewport=Viewport(width=1280, height=800, scroll_y=scroll_y, page_height=page_height),
        elements=[
            Element(id="e-000001", role="link", tag="a", label="Log out", href=BASE + "/logout"),
            Element(id="e-000002", role="link", tag="a", label="Home", href=BASE + "/"),
            Element(id="e-000003", role="link", tag="a", label="Deals", href=BASE + "/deals#top"),
            Element(
                id="e-000004", role="link", tag="a", label="Partner", href="https://other.test/"
            ),
            Element(
                id="e-000005",
                role="spinbutton",
                tag="input",
                type="number",
                label="Quantity",
                value="1",
                required=True,
                constraints=Constraints(min="0", max="99"),
                form_id="form-1",
            ),
            Element(
                id="e-000006", role="textbox", tag="input", label="Card number", form_id="form-2"
            ),
        ],
        forms=[
            Form(id="form-1", field_ids=["e-000005"], is_payment=False),
            Form(id="form-2", field_ids=["e-000006"], is_payment=True),
        ],
        messages=["Quantity must be between 1 and 99"],
    )


def planner(llm: ScriptedProvider, max_repairs: int = 2) -> Planner:
    return Planner(
        llm, BASE, Guard(BASE), max_steps=30, max_repairs=max_repairs, deny_list=DEFAULT_DENY_LIST
    )


async def decide(
    p: Planner, o: Observation | None = None, visited: list[str] | None = None
) -> Decision:
    return await p.decide(
        Snapshot(o or obs(), JPEG),
        history=[],
        visited=visited if visited is not None else [BASE + "/", BASE + "/cart"],
        bug_titles=["Script error on home page"],
        seconds_left=200,
    )


# --------------------------------------------------------------------------- prompts


def test_system_prompt_contains_rules_and_catalogue() -> None:
    text = prompts.system_prompt(BASE + "/start", DEFAULT_DENY_LIST, focus="the checkout")
    assert "website at http://shop.test/start" in text
    assert "Stay on http://shop.test." in text
    assert "log ?out" in text
    assert "- Focus: the checkout" in text
    assert "' OR '1'='1" in text
    assert '"type": "finish"' in text
    assert "$" not in text.replace("$50", "")  # every placeholder filled


def test_step_prompt_lists_elements_history_and_unvisited_links() -> None:
    history = [
        StepRecord(
            index=3,
            url_before=BASE + "/products/1",
            url_after=BASE + "/cart",
            action=ClickAction(element_id="e-0000aa", reasoning="r"),
            target_label="Add to cart",
            outcome=StepOutcome.SUCCESS,
            duration_ms=10,
            started_at=datetime.now(UTC),
        ),
        StepRecord(
            index=4,
            url_before=BASE + "/cart",
            url_after=BASE + "/cart",
            action=ClickAction(element_id="e-000001", reasoning="r"),
            target_label="Log out",
            outcome=StepOutcome.BLOCKED,
            error="'Log out' matches the deny-list",
            duration_ms=0,
        ),
    ]
    text = prompts.step_prompt(
        obs(),
        max_steps=30,
        seconds_left=123.9,
        history=history,
        visited=[BASE + "/", BASE + "/cart"],
        bug_titles=["A", "B"],
    )
    assert "Step 5 of 30 (26 steps and about 123 seconds left)." in text
    assert (
        'e-000005 | spinbutton | Quantity | type=number value="1" required min=0 max=99 form=form-1'
        in text
    )
    assert "e-000006 | textbox | Card number | form=form-2 (PAYMENT - do not use)" in text
    assert 'not visited yet: "Log out" (/logout), "Deals" (/deals)' in text
    assert "Partner" not in text.split("not visited yet:")[1].split("\n")[0]
    assert '3. click e-0000aa "Add to cart" -> success, now /cart' in text
    assert (
        "4. click e-000001 \"Log out\" -> blocked ('Log out' matches the deny-list), now /cart"
        in text
    )
    assert "Visible messages: Quantity must be between 1 and 99" in text
    assert "Bugs already found (do not chase these again): A; B" in text
    assert "$" not in text


@pytest.mark.parametrize(
    ("action", "text"),
    [
        (
            TypeAction(element_id="e-000005", text="x" * 60, submit=True, reasoning="r"),
            f'type "{"x" * 39}…" into e-000005 "Qty" and submit',
        ),
        (
            SelectAction(element_id="e-000005", option="M", reasoning="r"),
            'select "M" in e-000005 "Qty"',
        ),
        (NavigateAction(url="/deals", reasoning="r"), "navigate to /deals"),
        (BackAction(reasoning="r"), "go back"),
        (ScrollAction(direction="up", reasoning="r"), "scroll up"),
        (FinishAction(reasoning="r"), "finish"),
        (None, "(no action)"),
    ],
)
def test_describe_action(action: object, text: str) -> None:
    assert prompts.describe_action(action, "Qty") == text  # type: ignore[arg-type]


def test_decoding_schema_is_a_flat_superset_of_the_strict_schema() -> None:
    from jsonschema import Draft202012Validator

    loose = Draft202012Validator(decoding_schema())
    for path in examples("action", "valid"):
        assert loose.is_valid(json.loads(path.read_text())), path.name
    props = decoding_schema()["properties"]
    assert list(props)[:2] == ["reasoning", "type"]  # think first, then act
    assert "oneOf" not in json.dumps(decoding_schema())
    assert "$ref" not in json.dumps(decoding_schema())  # nothing to resolve: no $defs


# --------------------------------------------------------------------------- planner


async def test_valid_reply_is_used_directly() -> None:
    llm = ScriptedProvider(
        [
            {
                "reasoning": "boundary",
                "type": "type",
                "element_id": "e-000005",
                "text": "-1",
                "submit": True,
            }
        ]
    )
    d = await decide(planner(llm))
    assert isinstance(d.action, TypeAction)
    assert (d.llm_calls, d.invalid_outputs, d.used_fallback) == (1, 0, False)
    request = llm.requests[0]
    assert request.messages[0].images == (JPEG,)
    assert request.json_schema == decoding_schema()
    assert request.temperature == 0.2


async def test_invalid_reply_is_repaired() -> None:
    llm = ScriptedProvider(
        ["I think we should click", {"reasoning": "r", "type": "click", "element_id": "e-000002"}]
    )
    d = await decide(planner(llm))
    assert isinstance(d.action, ClickAction)
    assert (d.llm_calls, d.invalid_outputs, d.used_fallback) == (2, 1, False)
    repair = llm.requests[1].messages
    assert [m.role for m in repair] == ["user", "assistant", "user"]
    assert repair[1].text == "I think we should click"
    assert "Your previous reply was invalid: the reply is not valid JSON" in repair[2].text


async def test_three_invalid_replies_fall_back_to_an_unvisited_safe_link() -> None:
    llm = ScriptedProvider(
        ["{}", "nope", '{"type": "click", "element_id": "e-999999", "reasoning": "r"}']
    )
    d = await decide(planner(llm))
    # e-000001 "Log out" is unvisited but denied; e-000002 is visited; e-000003 is next.
    assert d.action == ClickAction(
        element_id="e-000003", reasoning=d.action.reasoning, test_intent="explore"
    )
    assert (d.llm_calls, d.invalid_outputs, d.used_fallback) == (3, 3, True)
    assert d.errors == ["element_id e-999999 is not in the current observation"]
    assert len(d.replies) == 3


async def test_fallback_scrolls_then_goes_back() -> None:
    p = planner(ScriptedProvider(then="garbage"), max_repairs=0)
    every_link = [BASE + "/", BASE + "/deals", BASE + "/cart", BASE + "/logout"]
    d = await decide(p, obs(scroll_y=0, page_height=2000), visited=every_link)
    assert isinstance(d.action, ScrollAction)
    assert d.llm_calls == 1
    d = await decide(p, obs(scroll_y=1200, page_height=2000), visited=every_link)
    assert isinstance(d.action, BackAction)


async def test_finish_is_returned_as_an_action() -> None:
    d = await decide(planner(ScriptedProvider()))
    assert isinstance(d.action, FinishAction)


async def test_all_providers_down_propagates() -> None:
    with pytest.raises(ProviderChainError):
        await decide(planner(ScriptedProvider([ProviderChainError({"x": "down"})])))


def test_action_adapter_round_trip() -> None:
    action = TypeAction(element_id="e-000005", text="-1", reasoning="r")
    assert ACTION_ADAPTER.validate_json(action.model_dump_json()) == action


# --------------------------------------------------------------------------- repeats


def done(index: int, action: object, url: str = BASE + "/cart", ok: bool = True) -> StepRecord:
    return StepRecord(
        index=index,
        url_before=url,
        url_after=url,
        action=action,
        outcome=StepOutcome.SUCCESS if ok else StepOutcome.FAILED,
        duration_ms=10,
        started_at=datetime.now(UTC),
    )


TYPE_99 = {"reasoning": "big", "type": "type", "element_id": "e-000005", "text": "99"}


async def test_an_exact_repeat_is_sent_back_for_repair() -> None:
    history = [done(5, TypeAction(element_id="e-000005", text="99", reasoning="big"))]
    llm = ScriptedProvider([TYPE_99, TYPE_99 | {"text": "-1"}])
    decision = await planner(llm).decide(
        Snapshot(obs(), JPEG), history=history, visited=[], bug_titles=[], seconds_left=60
    )
    assert isinstance(decision.action, TypeAction)
    assert decision.action.text == "-1"
    assert decision.invalid_outputs == 1
    assert "repeats step 5 exactly" in llm.requests[1].messages[-1].text


async def test_endless_repeats_end_in_the_fallback() -> None:
    history = [done(5, TypeAction(element_id="e-000005", text="99", reasoning="big"))]
    decision = await planner(ScriptedProvider([TYPE_99] * 3)).decide(
        Snapshot(obs(), JPEG), history=history, visited=[], bug_titles=[], seconds_left=60
    )
    assert decision.used_fallback
    assert decision.errors[0].startswith("this action repeats step 5")


@pytest.mark.parametrize(
    ("earlier", "allowed"),
    [
        (done(5, TypeAction(element_id="e-000005", text="99", reasoning="r")), False),
        (done(5, TypeAction(element_id="e-000005", text="99", submit=True, reasoning="r")), True),
        (done(5, TypeAction(element_id="e-000005", text="98", reasoning="r")), False),  # same class
        (done(5, TypeAction(element_id="e-000005", text="-1", reasoning="r")), True),
        (done(5, TypeAction(element_id="e-000005", text="99", reasoning="r"), ok=False), True),
        (done(5, TypeAction(element_id="e-000005", text="99", reasoning="r"), BASE + "/"), True),
    ],
)
async def test_what_counts_as_a_repeat(earlier: StepRecord, allowed: bool) -> None:
    llm = ScriptedProvider([TYPE_99])
    decision = await planner(llm).decide(
        Snapshot(obs(), JPEG), history=[earlier], visited=[], bug_titles=[], seconds_left=60
    )
    assert (decision.invalid_outputs == 0) is allowed


async def test_repeats_are_only_checked_in_a_short_window() -> None:
    scroll = ScrollAction(direction="down", reasoning="r")
    history = [
        done(1, TypeAction(element_id="e-000005", text="99", reasoning="r")),
        *(done(i, scroll) for i in range(2, 5)),
    ]
    decision = await planner(ScriptedProvider([TYPE_99])).decide(
        Snapshot(obs(), JPEG), history=history, visited=[], bug_titles=[], seconds_left=60
    )
    assert decision.invalid_outputs == 0


@pytest.mark.parametrize(
    ("earlier", "reply"),
    [
        (ScrollAction(direction="down", reasoning="r"), {"type": "scroll", "direction": "down"}),
        (BackAction(reasoning="r"), {"type": "back"}),
    ],
)
async def test_scroll_and_back_may_repeat(earlier: object, reply: dict[str, str]) -> None:
    llm = ScriptedProvider([{"reasoning": "again"} | reply])
    decision = await planner(llm).decide(
        Snapshot(obs(), JPEG),
        history=[done(5, earlier)],
        visited=[],
        bug_titles=[],
        seconds_left=60,
    )
    assert decision.invalid_outputs == 0


@pytest.mark.parametrize(
    ("earlier", "reply"),
    [
        (
            ClickAction(element_id="e-000002", reasoning="r"),
            {"type": "click", "element_id": "e-000002"},
        ),
        (
            NavigateAction(url="/deals", reasoning="r"),
            {"type": "navigate", "url": BASE + "/deals#top"},
        ),
    ],
)
async def test_clicks_and_navigation_repeats_are_caught(
    earlier: object, reply: dict[str, str]
) -> None:
    llm = ScriptedProvider(
        [{"reasoning": "again"} | reply], then={"reasoning": "r", "type": "back"}
    )
    decision = await planner(llm).decide(
        Snapshot(obs(), JPEG),
        history=[done(5, earlier)],
        visited=[],
        bug_titles=[],
        seconds_left=60,
    )
    assert decision.invalid_outputs == 1
    assert isinstance(decision.action, BackAction)


def test_unsubmitted_typing_is_marked_in_the_history() -> None:
    typed = TypeAction(element_id="e-000005", text="99", reasoning="r")
    assert prompts.describe_action(typed).endswith("(not submitted)")
    assert prompts.describe_action(typed.model_copy(update={"submit": True})).endswith("and submit")


async def test_a_reworded_long_text_is_still_a_repeat() -> None:
    long_a = "A very long text to test the input field. " * 30
    long_b = "Another very long text, worded differently. " * 30
    history = [done(5, TypeAction(element_id="e-000005", text=long_a, reasoning="r"))]
    llm = ScriptedProvider([TYPE_99 | {"text": long_b}, TYPE_99 | {"text": "abc"}])
    decision = await planner(llm).decide(
        Snapshot(obs(), JPEG), history=history, visited=[], bug_titles=[], seconds_left=60
    )
    assert isinstance(decision.action, TypeAction)
    assert decision.action.text == "abc"
    assert decision.invalid_outputs == 1


async def test_long_text_placeholder_is_expanded() -> None:
    llm = ScriptedProvider([TYPE_99 | {"text": "LONG_TEXT", "submit": True}])
    decision = await planner(llm).decide(
        Snapshot(obs(), JPEG), history=[], visited=[], bug_titles=[], seconds_left=60
    )
    assert isinstance(decision.action, TypeAction)
    assert decision.action.text == "A" * 5000
    assert decision.action.submit
    assert "LONG_TEXT" in llm.requests[0].system  # the catalogue explains it


def test_placeholder_expansion_respects_the_schema_limit() -> None:
    from bughunter_agent.planner import expand_placeholders

    many = TypeAction(element_id="e-000005", text="LONG_TEXT " * 3, reasoning="r")
    assert len(expand_placeholders(many).text) == 10_000  # type: ignore[union-attr]
    plain = ScrollAction(direction="down", reasoning="r")
    assert expand_placeholders(plain) is plain


def form_page(payment: bool = False, button: bool = True) -> Observation:
    elements = [
        Element(id="e-00000a", role="textbox", tag="input", label="Name", form_id="f-1"),
        Element(id="e-00000b", role="textbox", tag="input", label="", form_id="f-1"),
    ]
    if button:
        elements.append(
            Element(id="e-00000c", role="button", tag="button", label="Sign up", form_id="f-1")
        )
    return Observation(
        step=3,
        url=BASE + "/signup",
        title="Sign up",
        viewport=Viewport(width=1280, height=800, scroll_y=0, page_height=800),
        elements=elements,
        forms=[Form(id="f-1", field_ids=["e-00000a", "e-00000b"], is_payment=payment)],
    )


@pytest.mark.parametrize(
    ("page", "pending", "expected"),
    [
        (
            form_page(),
            {"f-1": ["Name", ""]},
            "Typed but NOT submitted yet: Name, (unlabelled). To see the result, "
            'click e-00000c "Sign up".',
        ),
        (
            form_page(button=False),
            {"f-1": ["Name"]},
            'Typed but NOT submitted yet: Name. To see the result, type with "submit": true.',
        ),
        (form_page(payment=True), {"f-1": ["Name"]}, ""),
        (form_page(), {"other-form": ["Name"]}, ""),
        (form_page(), {"f-1": []}, ""),
        (
            obs(),
            {"form-1": ["Quantity"], "form-2": ["Card number"]},  # form-2 is a payment form
            'Typed but NOT submitted yet: Quantity. To see the result, type with "submit": true.',
        ),
    ],
)
def test_pending_line(
    page: Observation, pending: dict[str | None, list[str]], expected: str
) -> None:
    assert prompts.pending_line(page, pending) == expected


async def test_the_step_prompt_reminds_of_unsubmitted_forms() -> None:
    llm = ScriptedProvider([{"reasoning": "r", "type": "back"}])
    await planner(llm).decide(
        Snapshot(form_page(), JPEG),
        history=[],
        visited=[],
        bug_titles=[],
        seconds_left=60,
        unsubmitted={"f-1": ["Name"]},
    )
    assert "Typed but NOT submitted yet: Name." in llm.requests[0].messages[0].text


async def test_a_reply_cut_off_at_the_output_limit_is_repaired() -> None:
    # a runaway answer stopped by MAX_OUTPUT_TOKENS: unfinished JSON
    cut_off = '{"type": "click", "element_id": "e-000002", "reasoning": "' + "again and " * 200
    llm = ScriptedProvider([cut_off, {"reasoning": "r", "type": "click", "element_id": "e-000002"}])
    d = await decide(planner(llm))
    assert isinstance(d.action, ClickAction)
    assert (d.llm_calls, d.invalid_outputs, d.used_fallback) == (2, 1, False)
    assert {r.max_output_tokens for r in llm.requests} == {MAX_OUTPUT_TOKENS}


LOOPING = DegenerateOutputError("token repeat limit reached")


async def test_a_looping_answer_is_repaired_with_a_different_prompt() -> None:
    llm = ScriptedProvider([LOOPING, {"reasoning": "r", "type": "click", "element_id": "e-000002"}])
    d = await decide(planner(llm))
    assert isinstance(d.action, ClickAction)
    assert (d.llm_calls, d.invalid_outputs, d.used_fallback) == (2, 1, False)
    repair = llm.requests[1].messages
    assert [m.role for m in repair] == ["user", "assistant", "user"]
    assert "kept repeating the same text" in repair[2].text
    assert llm.requests[1].messages != llm.requests[0].messages


async def test_an_answer_that_keeps_looping_ends_in_the_fallback() -> None:
    llm = ScriptedProvider([LOOPING] * 3)
    d = await decide(planner(llm))
    assert (d.llm_calls, d.invalid_outputs, d.used_fallback) == (3, 3, True)
    assert d.action is not None
