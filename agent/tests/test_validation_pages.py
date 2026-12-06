"""The validation rule on the real shop pages that produced false positives in the first
evaluation (reports/eval-ai-vs-random): the page's own rejection is recognised, so the logic
judge is not asked; an accepted invalid input (VAL-4) still goes to the judge."""

from bughunter_agent.browser.observe import observe
from bughunter_agent.browser.session import BrowserSession
from bughunter_agent.detectors.validation import rejection
from bughunter_agent.inputs import TypedInput


async def submit(session: BrowserSession, url: str, fields: dict[str, str]) -> list[TypedInput]:
    """Fill the fields (by label) and submit; return them as typed inputs of the page."""
    page = session.page
    await page.goto(url)
    before = await observe(page, 1)
    typed = []
    for label, value in fields.items():
        element = next(e for e in before.observation.elements if e.label == label)
        await page.get_by_label(label, exact=True).fill(value)
        typed.append(TypedInput(element.id, label, value, "edge", element.form_id, element.type))
    await page.get_by_label(next(iter(fields)), exact=True).press("Enter")
    await page.wait_for_load_state("load")
    return typed


async def test_signup_with_an_empty_name_is_rejected_by_the_page(
    session: BrowserSession, shop: str
) -> None:
    (name,) = await submit(session, shop + "/signup", {"Name": ""})
    after = await observe(session.page, 2)
    assert "Please enter your name" in (rejection(name, after) or "")


async def test_checkout_with_an_empty_name_is_rejected_by_the_page(
    session: BrowserSession, shop: str
) -> None:
    await session.page.goto(shop + "/products/1")
    await session.page.click("text=Add to cart")
    (name,) = await submit(session, shop + "/checkout", {"Full name": ""})
    after = await observe(session.page, 2)
    assert "Please enter your name" in (rejection(name, after) or "")


async def test_a_negative_quantity_is_blocked_by_the_browser(
    clean_session: BrowserSession, clean_shop: str
) -> None:
    (quantity,) = await submit(clean_session, clean_shop + "/products/1", {"Quantity": "-1"})
    after = await observe(clean_session.page, 2)
    assert "browser blocked" in (rejection(quantity, after) or "")


async def test_accepted_mismatched_passwords_are_not_called_rejected(
    session: BrowserSession, shop: str
) -> None:
    # VAL-4 on the buggy shop: the welcome page replaces the form, so the judge decides
    fields = {
        "Name": "Ann",
        "Email": "ann@example.com",
        "Password (at least 8 characters)": "longpassword1",
        "Confirm password": "different-pass",
    }
    typed = await submit(session, shop + "/signup", fields)
    after = await observe(session.page, 2)
    assert "Welcome" in after.observation.title
    assert all(rejection(i, after) is None for i in typed)
