"""The random-click baseline (US-29): it reads real step prompts, is reproducible with a
seed and never touches payment forms or disabled elements."""

import json
from collections import Counter

from bughunter_agent import prompts
from bughunter_agent.baseline import NO_FINDINGS, VALUES, RandomProvider, options, rows
from bughunter_agent.llm.base import LLMRequest, Message
from bughunter_agent.models import Element, Form, Observation, Viewport

BASE = "http://shop.test"


def page(*elements: Element, forms: list[Form] | None = None) -> str:
    observation = Observation(
        step=1,
        url=BASE + "/",
        title="Shop",
        viewport=Viewport(width=1280, height=800, scroll_y=0, page_height=800),
        elements=list(elements),
        forms=forms,
    )
    return prompts.step_prompt(
        observation, max_steps=30, seconds_left=100, history=[], visited=[], bug_titles=[]
    )


LINK = Element(id="e-000001", role="link", tag="a", label="Deals", href=BASE + "/deals")
FIELD = Element(id="e-000002", role="textbox", tag="input", label="Name", form_id="form-1")
SELECT = Element(
    id="e-000003", role="combobox", tag="select", label="Colour", options=["Red", "Blue | Navy"]
)
CARD = Element(id="e-000004", role="textbox", tag="input", label="Card", form_id="form-2")
OFF = Element(id="e-000005", role="button", tag="button", label="Buy", disabled=True)
FORMS = [
    Form(id="form-1", field_ids=["e-000002"], is_payment=False),
    Form(id="form-2", field_ids=["e-000004"], is_payment=True),
]


def test_rows_are_read_from_a_real_step_prompt() -> None:
    found = rows(page(LINK, FIELD, SELECT, forms=FORMS[:1]))
    assert [(r.id, r.role, r.label) for r in found] == [
        ("e-000001", "link", "Deals"),
        ("e-000002", "textbox", "Name"),
        ("e-000003", "combobox", "Colour"),
    ]
    assert "form=form-1" in found[1].details
    assert options(found[2].details) == ["Red", "Blue", "Navy"]  # '|' inside an option splits
    assert options("type=text") == []


def choices(prompt: str, seed: int = 7, n: int = 300) -> list[dict[str, object]]:
    rng = RandomProvider(seed)
    return [rng.choose(prompt) for _ in range(n)]


def test_every_kind_of_action_is_used() -> None:
    actions = choices(page(LINK, FIELD, SELECT, forms=FORMS[:1]))
    kinds = Counter(a["type"] for a in actions)
    assert set(kinds) == {"click", "type", "select", "back", "scroll"}
    typed = [a for a in actions if a["type"] == "type"]
    assert {a["text"] for a in typed} <= set(VALUES)
    assert {a["submit"] for a in typed} == {True, False}
    assert all(a["option"] in {"Red", "Blue", "Navy"} for a in actions if a["type"] == "select")


def test_payment_fields_and_disabled_buttons_are_never_chosen() -> None:
    actions = choices(page(CARD, OFF, LINK, forms=FORMS))
    assert {a.get("element_id") for a in actions} <= {"e-000001", None}


def test_an_empty_page_means_going_back() -> None:
    assert {a["type"] for a in choices(page(), n=20)} == {"back"}


def test_the_same_seed_gives_the_same_run() -> None:
    prompt = page(LINK, FIELD, SELECT, forms=FORMS[:1])
    assert choices(prompt, seed=3) == choices(prompt, seed=3)
    assert choices(prompt, seed=3) != choices(prompt, seed=4)
    assert choices(prompt, seed="1/buggy/1") == choices(prompt, seed="1/buggy/1")  # type: ignore[arg-type]


async def test_provider_answers_planner_and_judge_requests() -> None:
    provider = RandomProvider(1)
    prompt = page(LINK)
    planned = await provider.complete(
        LLMRequest(system="s", messages=(Message("user", prompt), Message("user", "repair")))
    )
    assert json.loads(planned.text)["type"] in {"click", "back", "scroll"}
    judged = await provider.complete(
        LLMRequest(system="s", messages=(Message("user", "x"),), purpose="logic")
    )
    assert judged.text == NO_FINDINGS
    assert provider.calls == 2
    assert provider.name == "random"
