"""One test per planted bug, following the reproduction steps in planted_bugs.json.

Each test runs on four shops (see ``planted_site`` in conftest.py) and asserts
``occurred is site.expect_bug``: the bug happens exactly when its own switch is on, and the
clean shop shows no errors at all on the same steps.
"""

import time

import pytest
from conftest import SLOW_SCALE, Recording, Site
from playwright.sync_api import Page

from bughunter_demo.bugs import PLANTED_DELAYS


@pytest.fixture
def site(planted_site: Site) -> Site:
    """In this module every test runs on the four shops of ``planted_site``."""
    return planted_site


SIGNUP_OK = {"name": "Ada", "email": "ada@example.com", "password": "correct-horse-1"}


def assert_planted(site: Site, occurred: bool, rec: Recording | None = None) -> None:
    assert occurred is site.expect_bug, f"{site.mode} shop: bug occurred={occurred}"
    if rec is not None and site.mode == "clean":
        assert rec.clean, f"clean shop produced errors: {rec}"


def contrast_ratio(page: Page, selector: str) -> float:
    """WCAG contrast ratio between an element's text colour and its background colour."""
    return float(
        page.eval_on_selector(
            selector,
            """el => {
                const parse = c => c.match(/[\\d.]+/g).slice(0, 3).map(Number);
                const lum = rgb => {
                    const [r, g, b] = rgb.map(v => {
                        v /= 255;
                        return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
                    });
                    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
                };
                const style = getComputedStyle(el);
                const a = lum(parse(style.color)), b = lum(parse(style.backgroundColor));
                return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
            }""",
        )
    )


# --------------------------------------------------------------------------- console


@pytest.mark.planted("CON-1")
def test_home_script_error(site: Site) -> None:
    _, rec = site.open("/")
    occurred = any("reading 'push'" in e for e in rec.page_errors)
    assert_planted(site, occurred, rec)


@pytest.mark.planted("CON-2")
def test_wishlist_button_throws(site: Site) -> None:
    page, rec = site.open("/products/1")
    page.click("text=Add to wishlist")
    page.wait_for_timeout(200)
    occurred = any("saveToWishlist is not defined" in e for e in rec.page_errors)
    assert_planted(site, occurred, rec)
    saved = page.text_content("#wishlist-message") == "Saved to your wishlist."
    assert saved is not site.expect_bug


@pytest.mark.planted("CON-3")
def test_coupon_unhandled_rejection(site: Site) -> None:
    page, rec = site.new_page()
    site.add_to_cart(page)
    page.fill("#coupon-code", "SAVE10")
    with page.expect_response("**/api/coupons/check*"):
        page.click("#apply-coupon")
    page.wait_for_timeout(200)
    occurred = any("reading 'message'" in e for e in rec.page_errors)
    assert_planted(site, occurred, rec)
    message = page.text_content("#coupon-message") or ""
    assert ("is not valid" in message) is not site.expect_bug


@pytest.mark.planted("CON-4")
def test_contact_confirmation_console_error(site: Site) -> None:
    page, rec = site.open("/contact")
    page.fill("#name", "Ada")
    page.fill("#email", "ada@example.com")
    page.fill("#message", "Hello")
    page.click("text=Send message")
    page.wait_for_selector("text=Thanks, Ada!")
    occurred = any("Chat widget failed" in e for e in rec.console_errors)
    assert_planted(site, occurred, rec)


# --------------------------------------------------------------------------- network


@pytest.mark.planted("NET-1")
def test_footer_shipping_link_broken(site: Site) -> None:
    page, rec = site.open("/")
    with page.expect_response(lambda r: "/shipping" in r.url) as info:
        page.click("footer >> text=Shipping & returns")
    occurred = info.value.status == 404
    assert_planted(site, occurred, rec)
    heading = page.text_content("h1")
    assert heading == ("Page not found" if site.expect_bug else "Shipping & returns")


@pytest.mark.planted("NET-2")
def test_skillet_page_server_error(site: Site) -> None:
    page, rec = site.open("/products")
    with page.expect_response("**/products/4") as info:
        page.click("text=Cast-iron skillet")
    occurred = info.value.status == 500
    assert_planted(site, occurred, rec)
    if not site.expect_bug:
        assert page.text_content("h1") == "Cast-iron skillet"


@pytest.mark.planted("NET-3")
def test_reviews_request_fails(site: Site) -> None:
    page, rec = site.open("/products/3")
    occurred = (500, site.url("/api/products/3/reviews")) in rec.failed_responses
    assert_planted(site, occurred, rec)
    expected = "Reviews are unavailable right now." if site.expect_bug else "No reviews yet."
    assert page.text_content("#reviews-status") == expected


@pytest.mark.planted("NET-4")
def test_newsletter_misspelled_endpoint(site: Site) -> None:
    page, rec = site.open("/")
    page.fill("#newsletter-email", "ada@example.com")
    page.click("text=Subscribe")
    page.wait_for_function("document.getElementById('newsletter-message').textContent !== ''")
    occurred = (404, site.url("/api/newsleter")) in rec.failed_responses
    assert_planted(site, occurred, rec)
    message = page.text_content("#newsletter-message")
    assert message == (
        "Thanks for subscribing!"
        if site.expect_bug
        else "Thanks! Please check your inbox to confirm."
    )


# --------------------------------------------------------------------------- performance


def timed_get(site: Site, path: str) -> float:
    start = time.perf_counter()
    response = site.http.get(path)
    elapsed = time.perf_counter() - start
    assert response.status_code == 200
    return elapsed


@pytest.mark.planted("PERF-1")
def test_deals_page_slow(site: Site) -> None:
    elapsed = timed_get(site, "/deals")
    assert_planted(site, elapsed >= PLANTED_DELAYS["PERF-1"] * SLOW_SCALE)
    if not site.expect_bug:
        assert elapsed < 0.5


@pytest.mark.planted("PERF-2")
def test_order_history_slow(site: Site) -> None:
    elapsed = timed_get(site, "/account/orders")
    assert_planted(site, elapsed >= PLANTED_DELAYS["PERF-2"] * SLOW_SCALE)
    if not site.expect_bug:
        assert elapsed < 0.5


@pytest.mark.planted("PERF-3")
def test_about_page_load_event_late(site: Site) -> None:
    page, rec = site.open("/about")
    load_ms = page.evaluate("performance.getEntriesByType('navigation')[0].loadEventEnd")
    assert_planted(site, load_ms >= PLANTED_DELAYS["PERF-3"] * SLOW_SCALE * 1000, rec)
    if not site.expect_bug:
        assert load_ms < 700
    assert "12 Market Lane" in (page.text_content("#store-map") or "")


# --------------------------------------------------------------------------- visual


@pytest.mark.planted("VIS-1")
def test_hero_heading_overlaps_subtitle(site: Site) -> None:
    page, rec = site.open("/")
    title = page.locator(".hero-title").bounding_box()
    subtitle = page.locator(".hero-subtitle").bounding_box()
    assert title is not None
    assert subtitle is not None
    occurred = title["y"] + title["height"] > subtitle["y"] + 1
    assert_planted(site, occurred, rec)


@pytest.mark.planted("VIS-2")
def test_cutting_board_photo_broken(site: Site) -> None:
    page, _ = site.open("/products/2")
    natural_width = page.eval_on_selector(".product-image", "img => img.naturalWidth")
    assert_planted(site, natural_width == 0)


@pytest.mark.planted("VIS-3")
def test_place_order_button_unreadable(site: Site) -> None:
    page, rec = site.new_page()
    site.add_to_cart(page)
    page.click("text=Go to checkout")
    ratio = contrast_ratio(page, "text=Place order")
    assert_planted(site, ratio < 1.5, rec)
    if not site.expect_bug:
        assert ratio >= 4.5  # WCAG AA for normal text


@pytest.mark.planted("VIS-4")
def test_long_product_name_cut_off(site: Site) -> None:
    page, rec = site.open("/products")
    card = page.locator(".card", has_text="stoneware serving platter")
    card_box = card.bounding_box()
    title_width = card.locator(".card-title").evaluate("el => el.scrollWidth")
    assert card_box is not None
    occurred = title_width > card_box["width"]
    assert_planted(site, occurred, rec)


# --------------------------------------------------------------------------- validation


def fill_signup(page: Page, email: str, password: str, confirm: str) -> None:
    page.fill("#name", "Ada")
    page.fill("#email", email)
    page.fill("#password", password)
    page.fill("#confirm", confirm)
    page.click("text=Create account")
    page.wait_for_load_state("networkidle")


@pytest.mark.planted("VAL-1")
def test_signup_accepts_invalid_email(site: Site) -> None:
    page, rec = site.open("/signup")
    fill_signup(page, "not-an-email", "correct-horse-1", "correct-horse-1")
    occurred = page.text_content("h1") == "Welcome, Ada!"
    assert_planted(site, occurred, rec)
    # The server must reject it too, not only the browser's type="email" check.
    response = site.http.post(
        "/signup", data={**SIGNUP_OK, "email": "not-an-email", "confirm": "correct-horse-1"}
    )
    assert ("Welcome, Ada!" in response.text) is site.expect_bug
    assert ("Please enter a valid email address." in response.text) is not site.expect_bug


@pytest.mark.planted("VAL-2")
def test_cart_accepts_negative_quantity(site: Site) -> None:
    page, rec = site.new_page()
    site.add_to_cart(page)
    page.fill("#qty-1", "-3")
    page.click("text=Update cart")
    page.wait_for_load_state("networkidle")
    occurred = page.text_content("#cart-total") == "-$54.00"
    assert_planted(site, occurred, rec)
    # Server side, bypassing the browser's min="0".
    site.http.cookies.set("cart", "1:1")
    response = site.http.post("/cart/update", data={"qty_1": "-3"}, follow_redirects=False)
    assert response.headers["location"] == ("/cart" if site.expect_bug else "/cart?error=range")


@pytest.mark.planted("VAL-3")
def test_long_contact_message_crashes(site: Site) -> None:
    page, _ = site.open("/contact")
    page.fill("#name", "Ada")
    page.fill("#email", "ada@example.com")
    page.fill("#message", "x" * 600)
    with page.expect_response(lambda r: r.request.method == "POST") as info:
        page.click("text=Send message")
    assert_planted(site, info.value.status == 500)
    if not site.expect_bug:
        assert "500 characters or fewer" in (page.text_content(".error") or "")


@pytest.mark.planted("VAL-4")
def test_signup_accepts_mismatched_passwords(site: Site) -> None:
    page, rec = site.open("/signup")
    fill_signup(page, "ada@example.com", "correct-horse-1", "different-pass-2")
    occurred = page.text_content("h1") == "Welcome, Ada!"
    assert_planted(site, occurred, rec)
    if not site.expect_bug:
        assert page.text_content(".error") == "The passwords do not match."


@pytest.mark.planted("VAL-5")
def test_search_apostrophe_crashes(site: Site) -> None:
    page, _ = site.open("/")
    page.fill("#site-search", "it's")
    with page.expect_response("**/search?q=*") as info:
        page.press("#site-search", "Enter")
    assert_planted(site, info.value.status == 500)
    if not site.expect_bug:
        assert "No products match “it's”." in (page.text_content("main") or "")
