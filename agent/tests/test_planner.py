"""Prompts and the planner's validate / repair / fallback behaviour (FR-12, FR-13)."""

import json
from datetime import UTC, datetime

import pytest

from bughunter_agent import prompts
from bughunter_agent.actions import ACTION_ADAPTER, decoding_schema
from bughunter_agent.browser.observe import Snapshot
from bughunter_agent.guardrails import DEFAULT_DENY_LIST, Guard
from bughunter_agent.llm.base import ProviderChainError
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
from bughunter_agent.planner import Decision, Planner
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
