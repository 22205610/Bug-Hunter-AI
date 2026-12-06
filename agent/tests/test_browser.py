"""Observation, execution, evidence and guardrails, in a real browser against the demo shop."""

import pytest

from bughunter_agent.browser.executor import execute
from bughunter_agent.browser.observe import assign_ids, element_id, observe
from bughunter_agent.browser.session import BrowserConfig, BrowserSession, Evidence
from bughunter_agent.guardrails import Guard
from bughunter_agent.models import (
    BackAction,
    ClickAction,
    Element,
    FinishAction,
    Form,
    NavigateAction,
    Observation,
    ScrollAction,
    SelectAction,
    StepOutcome,
    TypeAction,
    Viewport,
)
from tests.helpers import eventually

R = "test"  # reasoning text for actions


def by_label(obs: Observation, label: str, role: str | None = None) -> Element:
    matches = [e for e in obs.elements if e.label == label and (role is None or e.role == role)]
    assert matches, f"no element labelled {label!r} in {[e.label for e in obs.elements]}"
    return matches[0]


# --------------------------------------------------------------------------- stable IDs


def test_element_id_is_deterministic_and_short() -> None:
    a = element_id("button", "button", "Add to cart", "", "", "/cart/add")
    assert a == element_id("button", "button", "ADD TO CART", "", "", "/CART/ADD")
    assert a != element_id("button", "button", "Add to wishlist", "", "", "/cart/add")
    assert len(a) == 8
    assert a.startswith("e-")


def test_duplicates_are_numbered_in_order() -> None:
    assert assign_ids(["e-aaaaaa", "e-bbbbbb", "e-aaaaaa", "e-aaaaaa"]) == [
        "e-aaaaaa",
        "e-bbbbbb",
        "e-aaaaaa-2",
        "e-aaaaaa-3",
    ]


# --------------------------------------------------------------------------- observation


async def test_observe_product_page(session: BrowserSession, shop: str) -> None:
    await session.page.goto(shop + "/products/1")
    snap = await observe(session.page, step=3)
    obs = snap.observation
    assert obs.step == 3
    assert obs.url == shop + "/products/1"
    assert obs.title == "Linen tea towel set · Pebble & Pine"
    assert snap.screenshot[:3] == b"\xff\xd8\xff"  # JPEG
    quantity = by_label(obs, "Quantity")
    assert (quantity.role, quantity.type, quantity.value) == ("spinbutton", "number", "1")
    assert quantity.constraints is not None
    assert (quantity.constraints.min, quantity.constraints.max) == ("1", "99")
    add = by_label(obs, "Add to cart")
    assert add.form_id == quantity.form_id
    form = obs.form_of(add)
    assert form is not None
    assert form.is_payment is False
    assert quantity.id in form.field_ids
    products = by_label(obs, "Products", role="link")
    assert products.href == shop + "/products"
    assert "Search products" in [e.label for e in obs.elements]  # label via <label for>
    assert len({e.id for e in obs.elements}) == len(obs.elements)


async def test_ids_are_stable_across_reloads_and_pages(session: BrowserSession, shop: str) -> None:
    await session.page.goto(shop + "/products/1")
    first = (await observe(session.page, 0)).observation
    await session.page.reload()
    again = (await observe(session.page, 1)).observation
    assert [e.id for e in first.elements] == [e.id for e in again.elements]
    await session.page.goto(shop + "/cart")
    cart = (await observe(session.page, 2)).observation
    # The header link "Products" is the same element on every page.
    assert by_label(first, "Products", "link").id == by_label(cart, "Products", "link").id


async def test_ids_are_written_into_the_page(session: BrowserSession, shop: str) -> None:
    await session.page.goto(shop + "/")
    obs = (await observe(session.page, 0)).observation
    tagged = await session.page.eval_on_selector_all("[data-bh-id]", "els => els.length")
    assert tagged == len(obs.elements)


async def test_hidden_elements_are_skipped_and_limit_applies(
    session: BrowserSession, shop: str
) -> None:
    await session.page.goto(shop + "/")
    await session.page.set_content(
        "<button>Visible</button><button style='display:none'>Gone</button>"
        "<button style='visibility:hidden'>Hidden</button><input type='hidden' name='t'>"
        "<div style='height:3000px'></div>"
        + "".join(f"<a href='/p{i}'>Link {i}</a>" for i in range(200))
    )
    obs = (await observe(session.page, 0, max_elements=150)).observation
    labels = [e.label for e in obs.elements]
    assert "Visible" in labels
    assert "Gone" not in labels
    assert "Hidden" not in labels
    assert len(obs.elements) == 150
    assert labels.index("Visible") == 0  # reading order kept


async def test_payment_form_and_messages_are_detected(session: BrowserSession, shop: str) -> None:
    await session.page.goto(shop + "/")
    await session.page.set_content(
        "<form name='pay'><label for='cc'>Card number</label><input id='cc' name='cardnumber'>"
        "<button>Pay now</button></form>"
        "<form name='news'><input aria-label='Email' type='email' required></form>"
        "<p role='alert'>Please enter a valid email address.</p>"
        "<select aria-label='Size'><option>S</option><option selected>M</option></select>"
    )
    obs = (await observe(session.page, 0)).observation
    pay = by_label(obs, "Pay now")
    pay_form = obs.form_of(pay)
    assert pay_form is not None
    assert pay_form.is_payment is True
    email = by_label(obs, "Email")
    assert email.required is True
    email_form = obs.form_of(email)
    assert email_form is not None
    assert email_form.is_payment is False
    assert obs.messages == ["Please enter a valid email address."]
    size = by_label(obs, "Size")
    assert (size.role, size.options, size.value) == ("combobox", ["S", "M"], "M")


# --------------------------------------------------------------------------- execution


async def test_execute_every_action_type(clean_session: BrowserSession, clean_shop: str) -> None:
    page = clean_session.page
    await page.goto(clean_shop + "/products/1")
    obs = (await observe(page, 0)).observation
    quantity = by_label(obs, "Quantity")
    result = await execute(
        clean_session, TypeAction(element_id=quantity.id, text="3", reasoning=R), 0
    )
    assert result.outcome is StepOutcome.SUCCESS
    assert await page.input_value("#quantity") == "3"

    clean_session.start_step()
    add = by_label(obs, "Add to cart")
    result = await execute(clean_session, ClickAction(element_id=add.id, reasoning=R), 0)
    assert result.outcome is StepOutcome.SUCCESS
    assert page.url == clean_shop + "/cart"
    evidence = clean_session.finish_step()
    assert evidence.navigated
    assert evidence.load_ms is not None
    assert evidence.load_ms > 0

    for action in (
        ScrollAction(direction="down", reasoning=R),
        BackAction(reasoning=R),
        NavigateAction(url="/search?q=candle", reasoning=R),
        FinishAction(reasoning=R),
    ):
        assert (await execute(clean_session, action, 1)).outcome is StepOutcome.SUCCESS
    assert page.url == clean_shop + "/search?q=candle"


async def test_type_and_submit_and_select(clean_session: BrowserSession, clean_shop: str) -> None:
    page = clean_session.page
    await page.goto(clean_shop + "/")
    obs = (await observe(page, 0)).observation
    search = by_label(obs, "Search products", "searchbox")
    action = TypeAction(element_id=search.id, text="walnut", submit=True, reasoning=R)
    assert (await execute(clean_session, action, 0)).outcome is StepOutcome.SUCCESS
    assert "1 result for “walnut”" in (await page.text_content("main") or "")

    await page.set_content(
        "<select aria-label='Size'><option>S</option><option>M</option></select>"
    )
    obs = (await observe(page, 1)).observation
    size = by_label(obs, "Size")
    result = await execute(
        clean_session, SelectAction(element_id=size.id, option="M", reasoning=R), 1
    )
    assert result.outcome is StepOutcome.SUCCESS
    assert await page.eval_on_selector("select", "s => s.value") == "M"


async def test_element_rerendered_is_found_again(
    clean_session: BrowserSession, clean_shop: str
) -> None:
    page = clean_session.page
    await page.goto(clean_shop + "/products/1")
    obs = (await observe(page, 0)).observation
    wishlist = by_label(obs, "Add to wishlist")
    await page.evaluate(
        "document.querySelectorAll('[data-bh-id]').forEach(e => e.removeAttribute('data-bh-id'))"
    )
    result = await execute(clean_session, ClickAction(element_id=wishlist.id, reasoning=R), 0)
    assert result.outcome is StepOutcome.SUCCESS


async def test_missing_element_fails_without_raising(
    clean_session: BrowserSession, clean_shop: str
) -> None:
    await clean_session.page.goto(clean_shop + "/")
    result = await execute(clean_session, ClickAction(element_id="e-000000", reasoning=R), 0)
    assert result.outcome is StepOutcome.FAILED
    assert result.error == "element e-000000 is no longer on the page"


async def test_navigation_timeout_is_recorded(shop: str) -> None:
    """/account/orders takes 0.7 s at test speed; a 300 ms timeout turns it into a timeout."""
    async with BrowserSession(BrowserConfig(base_url=shop, navigation_timeout_ms=300)) as s:
        await s.page.goto(shop + "/")
        s.start_step()
        result = await execute(s, NavigateAction(url="/account/orders", reasoning=R), 0)
        evidence = s.finish_step()
    assert result.outcome is StepOutcome.FAILED
    assert evidence.navigation_timeout
    assert "Timeout 300ms exceeded" in (result.error or "")


# --------------------------------------------------------------------------- evidence


async def test_evidence_collects_errors_responses_and_dialogs(
    session: BrowserSession, shop: str
) -> None:
    page = session.page
    session.start_step()
    await page.goto(shop + "/products/3")  # NET-3: reviews API fails with 500
    await page.wait_for_load_state("networkidle")
    await page.evaluate("setTimeout(() => alert('hello'), 0)")
    await eventually(lambda: "alert: hello" in session.evidence.dialogs)
    await page.evaluate("console.error('boom from test')")
    await page.goto(shop + "/")  # CON-1: uncaught TypeError
    evidence = session.finish_step()
    assert (shop + "/api/products/3/reviews", 500) in [
        (r.url, r.status) for r in evidence.responses
    ]
    assert any(r.resource_type == "fetch" for r in evidence.responses)
    assert any("reading 'push'" in e for e in evidence.page_errors)
    assert any(c.type == "error" and c.text == "boom from test" for c in evidence.console)
    assert evidence.dialogs == ["alert: hello"]
    assert evidence.navigated
    assert evidence.elapsed_ms > 0


# --------------------------------------------------------------------------- guardrails


def guard_observation(url: str) -> Observation:
    return Observation(
        step=0,
        url=url,
        title="t",
        viewport=Viewport(width=1, height=1, scroll_y=0, page_height=1),
        elements=[
            Element(
                id="e-000001", role="link", tag="a", label="Partner", href="https://other.test/x"
            ),
            Element(id="e-000002", role="link", tag="a", label="Deals", href=url + "deals"),
            Element(id="e-000003", role="button", tag="button", label="Log out"),
            Element(
                id="e-000004", role="textbox", tag="input", label="Card number", form_id="form-1"
            ),
            Element(id="e-000005", role="link", tag="a", label="Mail us", href="mailto:a@b.co"),
            Element(id="e-000006", role="button", tag="button", label="Delete Account now"),
        ],
        forms=[Form(id="form-1", field_ids=["e-000004"], is_payment=True)],
    )


@pytest.mark.parametrize(
    ("action", "reason"),
    [
        (NavigateAction(url="https://other.test/", reasoning=R), "is outside http://shop.test"),
        (NavigateAction(url="/deals", reasoning=R), None),
        (ClickAction(element_id="e-000001", reasoning=R), "https://other.test/x is outside"),
        (ClickAction(element_id="e-000002", reasoning=R), None),
        (ClickAction(element_id="e-000003", reasoning=R), "'Log out' matches the deny-list"),
        (ClickAction(element_id="e-000006", reasoning=R), "matches the deny-list"),
        (TypeAction(element_id="e-000004", text="4242", reasoning=R), "is in a payment form"),
        (ClickAction(element_id="e-000005", reasoning=R), None),
        (ClickAction(element_id="e-999999", reasoning=R), "unknown element"),
        (ScrollAction(direction="down", reasoning=R), None),
    ],
)
def test_guard_layer_1(action: ClickAction, reason: str | None) -> None:
    result = Guard("http://shop.test").check(action, guard_observation("http://shop.test/"))
    if reason is None:
        assert result is None
    else:
        assert result is not None
        assert reason in result


def test_guard_deny_list_can_be_replaced_or_disabled() -> None:
    obs = guard_observation("http://shop.test/")
    click_logout = ClickAction(element_id="e-000003", reasoning=R)
    assert Guard("http://shop.test", deny_list_regex="").check(click_logout, obs) is None
    custom = Guard("http://shop.test", deny_list_regex="partner")
    assert custom.check(ClickAction(element_id="e-000001", reasoning=R), obs) is not None


async def test_guard_layer_2_blocks_other_origins(
    session: BrowserSession, shop: str, other_origin: str
) -> None:
    """Even if layer 1 were bypassed, the browser refuses to leave the target origin."""
    page = session.page
    await page.goto(shop + "/")
    session.start_step()
    result = await execute(session, NavigateAction(url=other_origin + "/", reasoning=R), 0)
    evidence = session.finish_step()
    assert result.outcome is StepOutcome.FAILED
    await page.wait_for_timeout(300)
    assert page.url == shop + "/"  # still on the shop, not on Chrome's error page
    assert evidence.blocked == [other_origin + "/"]
    assert evidence.failed_requests == []  # our own block is not reported as a site bug

    # A same-page link to another origin is blocked too.
    await page.set_content(f"<a href='{other_origin}/products'>Elsewhere</a>")
    await page.click("text=Elsewhere")
    await page.wait_for_timeout(300)
    assert page.url == shop + "/"


async def test_guard_layer_2_blocks_payment_hosts_and_new_tabs(
    session: BrowserSession, shop: str
) -> None:
    page = session.page
    await page.goto(shop + "/")
    session.start_step()
    blocked = await page.evaluate(
        "fetch('https://api.stripe.com/v1/charges').then(() => 'sent', () => 'blocked')"
    )
    await page.set_content(f"<a href='{shop}/products' target='_blank'>Open</a>")
    await page.click("text=Open")
    await eventually(  # the pop-up opens and is closed asynchronously
        lambda: (
            any(b.startswith("new tab:") for b in session.evidence.blocked)
            and len(page.context.pages) == 1
        )
    )
    evidence = session.finish_step()
    assert blocked == "blocked"
    assert "https://api.stripe.com/v1/charges" in evidence.blocked
    assert any(b.startswith("new tab:") for b in evidence.blocked)
    assert len(page.context.pages) == 1


async def test_recover_replaces_a_closed_page(
    clean_session: BrowserSession, clean_shop: str
) -> None:
    old = clean_session.page
    await old.goto(f"{clean_shop}/deals")
    await old.close()
    await clean_session.recover()
    assert clean_session.page is not old
    assert clean_session.page.url.rstrip("/") == clean_shop
    clean_session.start_step()
    await clean_session.page.evaluate("console.error('after recovery')")
    await eventually(lambda: bool(clean_session.evidence.console))
    assert [c.text for c in clean_session.finish_step().console] == ["after recovery"]


async def test_recover_needs_a_started_session(clean_shop: str) -> None:
    with pytest.raises(RuntimeError, match="not started"):
        await BrowserSession(BrowserConfig(base_url=clean_shop)).recover()


async def test_guard_layer_2_blocks_script_redirects(
    session: BrowserSession, shop: str, other_origin: str
) -> None:
    page = session.page
    await page.goto(shop + "/about")
    session.start_step()
    await page.evaluate(f"location.href = '{other_origin}/products'")
    await eventually(lambda: bool(session.evidence.blocked))
    assert page.url == shop + "/about"
    assert session.finish_step().blocked == [other_origin + "/products"]


async def test_async_errors_after_a_click_belong_to_that_step(
    session: BrowserSession, shop: str
) -> None:
    """CON-3: the coupon fetch starts after the click and its callback throws later; both
    must be in the click's evidence (Playwright's networkidle returns too early here)."""
    page = session.page
    await page.goto(shop + "/products/1")

    async def act(label: str, text: str | None = None) -> Evidence:
        observation = (await observe(page, 1)).observation
        target = next(e for e in observation.elements if e.label == label)
        action = (
            TypeAction(element_id=target.id, text=text, reasoning=R)
            if text is not None
            else ClickAction(element_id=target.id, reasoning=R)
        )
        session.start_step()
        assert (await execute(session, action, 1)).outcome is StepOutcome.SUCCESS
        return session.finish_step()

    await act("Add to cart")
    await act("Coupon code", "SAVE10")
    evidence = await act("Apply")
    assert any("reading 'message'" in e for e in evidence.page_errors)
    assert any("/api/coupons/check" in r.url for r in evidence.responses)


async def test_settle_waits_for_requests_that_start_late(
    clean_session: BrowserSession, clean_shop: str
) -> None:
    page = clean_session.page
    await page.goto(clean_shop + "/")
    clean_session.start_step()
    await page.evaluate("setTimeout(() => fetch('/healthz'), 150)")
    assert await clean_session.settle()
    assert [r.url for r in clean_session.finish_step().responses] == [clean_shop + "/healthz"]


async def test_settle_gives_up_on_a_busy_page(session: BrowserSession, shop: str) -> None:
    page = session.page
    await page.goto(shop + "/")
    await page.evaluate("() => { fetch('/deals'); }")  # PERF-1: slow at test speed too
    assert not await session.settle(quiet_ms=100, max_ms=150)


# --------------------------------------------------------------------------- validation state


async def test_observe_reports_a_field_the_browser_will_not_submit(
    clean_session: BrowserSession, clean_shop: str
) -> None:
    page = clean_session.page
    await page.goto(clean_shop + "/products/1")
    await page.fill("#quantity", "-1")
    await page.press("#quantity", "Enter")  # blocked by min=1: nothing is sent
    snapshot = await observe(page, 2)
    quantity = next(e for e in snapshot.observation.elements if e.label == "Quantity")
    assert quantity.invalid
    assert "1" in quantity.invalid  # "Value must be greater than or equal to 1."
    assert page.url == clean_shop + "/products/1"


async def test_a_form_without_browser_validation_has_no_invalid_fields(
    session: BrowserSession, shop: str
) -> None:
    page = session.page
    await page.goto(shop + "/healthz")
    await page.set_content(
        "<form novalidate><label>Age <input name=age type=number min=1 value=-5></label>"
        "<button>Send</button></form>"
        "<form><label>Code <input name=code required></label><button>Go</button></form>"
    )
    snapshot = await observe(page, 1)
    fields = {e.label: e.invalid for e in snapshot.observation.elements if e.tag == "input"}
    assert fields["Age"] is None  # novalidate: the browser submits it anyway
    assert fields["Code"]  # an empty required field: the browser would refuse
