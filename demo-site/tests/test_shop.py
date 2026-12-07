"""The shop works (both modes), the clean shop is really clean, and nothing hints at bugs."""

import re
import time
from collections.abc import Iterator
from urllib.parse import urljoin, urlparse

import httpx
import pytest
from conftest import LiveServer, Site
from playwright.sync_api import Browser

from bughunter_demo.config import Settings

# --------------------------------------------------------------------------- normal flows


def test_full_purchase(site: Site) -> None:
    page, _ = site.new_page()
    site.add_to_cart(page, product_id=2, quantity=2)
    assert page.text_content("#cart-total") == "$90.00"
    assert "Cart (2)" in (page.text_content("header") or "")
    page.click("text=Go to checkout")
    page.fill("#name", "Ada Lovelace")
    page.fill("#email", "ada@example.com")
    page.fill("#address", "12 Market Lane")
    page.click("button[type=submit] >> text=Place order")
    page.wait_for_selector("#order-number")
    assert re.fullmatch(r"PP-\d{4}", page.text_content("#order-number") or "")
    page.goto(site.url("/cart"))
    assert "Your cart is empty." in (page.text_content("main") or "")


def test_update_and_remove_items(site: Site) -> None:
    page, _ = site.new_page()
    site.add_to_cart(page, product_id=1)
    site.add_to_cart(page, product_id=3)
    page.fill("#qty-1", "3")
    page.fill("#qty-3", "0")
    page.click("text=Update cart")
    page.wait_for_load_state("networkidle")
    assert page.text_content("#cart-total") == "$54.00"
    assert page.locator("#qty-3").count() == 0


def test_checkout_validation(site: Site) -> None:
    empty_cart = site.http.post("/checkout", data={"name": "Ada"})
    assert empty_cart.status_code == 200
    assert "Your cart is empty." in empty_cart.text
    assert "Place order" not in empty_cart.text
    site.http.cookies.set("cart", "1:1")
    missing = site.http.post("/checkout", data={})
    for message in ("Please enter your name.", "valid email", "delivery address"):
        assert message in missing.text
    bad_email = site.http.post(
        "/checkout", data={"name": "Ada", "email": "nope", "address": "Lane"}
    )
    assert "Please enter a valid email address." in bad_email.text
    assert 'value="Ada"' in bad_email.text  # the form keeps what was typed


@pytest.mark.parametrize(
    ("quantity", "error"), [("abc", "number"), ("0", "range"), ("100", "range"), ("-1", "range")]
)
def test_add_to_cart_rejects_bad_quantity(site: Site, quantity: str, error: str) -> None:
    response = site.http.post(
        "/cart/add", data={"product_id": "1", "quantity": quantity}, follow_redirects=False
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/cart?error={error}"


def test_cart_update_rejects_non_numbers_and_too_many(site: Site) -> None:
    site.http.cookies.set("cart", "1:1")
    for value, error in (("x", "number"), ("100", "range")):
        response = site.http.post("/cart/update", data={"qty_1": value}, follow_redirects=False)
        assert response.headers["location"] == f"/cart?error={error}"
    page = site.http.get("/cart?error=range")
    assert "Quantity must be between 1 and 99" in page.text


def test_cart_update_without_a_field_keeps_the_item(site: Site) -> None:
    site.http.cookies.set("cart", "1:2|3:1")
    response = site.http.post("/cart/update", data={"qty_3": "4"}, follow_redirects=False)
    assert response.cookies["cart"] == "1:2|3:4"


def test_cart_quantity_is_capped(site: Site) -> None:
    site.http.cookies.set("cart", "1:98")
    response = site.http.post(
        "/cart/add", data={"product_id": "1", "quantity": "5"}, follow_redirects=False
    )
    assert response.cookies["cart"] == "1:99"


def test_unknown_product(site: Site) -> None:
    assert site.http.get("/products/999").status_code == 404
    assert "Page not found" in site.http.get("/products/999").text
    assert site.http.post("/cart/add", data={"product_id": "999"}).status_code == 404
    api = site.http.get("/api/products/999/reviews")
    assert (api.status_code, api.text) == (404, "")


def test_search(site: Site) -> None:
    assert "1 result for “candle”" in site.http.get("/search", params={"q": "candle"}).text
    assert "No products match “teapot”." in site.http.get("/search", params={"q": "teapot"}).text
    assert "for example “candle”" in site.http.get("/search").text
    escaped = site.http.get("/search", params={"q": "<b>x</b>"}).text
    assert "&lt;b&gt;x&lt;/b&gt;" in escaped
    assert "<b>x</b>" not in escaped


@pytest.mark.parametrize(
    ("form", "message"),
    [
        ({"email": "ada@example.com", "message": "Hi"}, "Please enter your name."),
        ({"name": "Ada", "email": "nope", "message": "Hi"}, "Please enter a valid email address."),
        ({"name": "Ada", "email": "ada@example.com", "message": "  "}, "Please enter a message."),
    ],
)
def test_contact_validation(site: Site, form: dict[str, str], message: str) -> None:
    response = site.http.post("/contact", data=form)
    assert response.status_code == 200
    assert message in response.text


def test_contact_accepts_exactly_500_characters(site: Site) -> None:
    form = {"name": "Ada", "email": "ada@example.com", "message": "x" * 500}
    assert "Thanks, Ada!" in site.http.post("/contact", data=form).text


@pytest.mark.parametrize(
    ("form", "message"),
    [
        (
            {"email": "a@b.co", "password": "longenough", "confirm": "longenough"},
            "Please enter your name.",
        ),
        (
            {"name": "Ada", "password": "longenough", "confirm": "longenough"},
            "Please enter your email address.",
        ),
        (
            {"name": "Ada", "email": "a@b.co", "password": "short", "confirm": "short"},
            "at least 8 characters",
        ),
    ],
)
def test_signup_validation(site: Site, form: dict[str, str], message: str) -> None:
    assert message in site.http.post("/signup", data=form).text


def test_signup_success(site: Site) -> None:
    form = {
        "name": "Ada",
        "email": "ada@example.com",
        "password": "longenough",
        "confirm": "longenough",
    }
    assert "Welcome, Ada!" in site.http.post("/signup", data=form).text


def test_json_endpoints(site: Site) -> None:
    assert site.http.get("/healthz").json() == {"status": "ok"}
    assert site.http.post("/api/newsletter", json={"email": "nope"}).json()["ok"] is False
    assert site.http.post("/api/newsletter", json={"email": "a@b.co"}).json()["ok"] is True
    coupon = site.http.get("/api/coupons/check", params={"code": " SAVE10 "}).json()
    assert coupon == {"valid": False, "message": "The coupon code “SAVE10” is not valid."}
    reviews = site.http.get("/api/products/1/reviews").json()
    assert reviews["average"] == 4.5
    assert len(reviews["reviews"]) == 2


def test_framework_pages_are_hidden(site: Site) -> None:
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert site.http.get(path).status_code == 404
    assert site.http.get("/favicon.ico").headers["content-type"] == "image/svg+xml"


def test_only_selected_bugs_are_on() -> None:
    """A subset (DEMO_BUGS=NET-2) turns on that bug and nothing else."""
    server = LiveServer(Settings(demo_bugs="NET-2", demo_slow_scale=0.2))
    server.start()
    try:
        with httpx.Client(base_url=server.base_url) as http:
            assert http.get("/products/4").status_code == 500
            assert http.get("/api/products/3/reviews").status_code == 200
            assert http.get("/search", params={"q": "it's"}).status_code == 200
            assert 'href="/shipping"' in http.get("/").text
    finally:
        server.stop()


# --------------------------------------------------------------------------- clean shop crawl

EXPECTED_PAGES = {
    "/",
    "/products",
    "/deals",
    "/account/orders",
    "/signup",
    "/cart",
    "/about",
    "/contact",
    "/shipping",
    *(f"/products/{i}" for i in range(1, 7)),
}


def crawl(site: Site, start: str = "/") -> dict[str, str]:
    """Visit every same-origin page linked from ``start``; return path -> HTML."""
    seen: dict[str, str] = {}
    queue = [start]
    while queue:
        path = queue.pop(0)
        if path in seen:
            continue
        response = site.http.get(path)
        seen[path] = response.text
        for href in re.findall(r'href="([^"#]+)"', response.text):
            url = urlparse(urljoin(site.url(path), href))
            if url.netloc == urlparse(site.base_url).netloc and not url.path.startswith("/static/"):
                queue.append(url.path)
    return seen


@pytest.fixture
def clean_site(servers: dict[str, LiveServer], browser: Browser) -> Iterator[Site]:
    with httpx.Client(base_url=servers["clean"].base_url, timeout=20) as http:
        site = Site("clean", servers["clean"].base_url, browser, http)
        yield site
        site.close()


def test_clean_shop_has_no_errors_and_is_fast(clean_site: Site) -> None:
    """With DEMO_BUGS=none every reachable page loads in < 1 s with no console errors, no failed
    requests and no broken images, so any bug reported there is a false positive."""
    pages = crawl(clean_site)
    assert set(pages) >= EXPECTED_PAGES, f"not reached: {EXPECTED_PAGES - set(pages)}"
    for path in sorted(pages):
        start = time.perf_counter()
        page, rec = clean_site.open(path)
        elapsed = time.perf_counter() - start
        load_ms = page.evaluate("performance.getEntriesByType('navigation')[0].loadEventEnd")
        assert rec.clean, f"{path}: {rec}"
        assert load_ms < 1000, f"{path}: load {load_ms} ms"
        assert elapsed < 3, f"{path}: {elapsed:.2f} s"
        broken = page.eval_on_selector_all(
            "img", "imgs => imgs.filter(i => i.naturalWidth === 0).length"
        )
        assert broken == 0, f"{path}: {broken} broken images"


def test_crawler_finds_the_broken_link_only_on_the_buggy_shop(site: Site) -> None:
    statuses = {path: site.http.get(path).status_code for path in crawl(site)}
    broken = {path for path, status in statuses.items() if status >= 400}
    # NET-2 (product 4) is a 500 on the buggy shop; NET-1 is the 404 footer link.
    assert broken == ({"/shipping-returns", "/products/4"} if site.buggy else set())


# --------------------------------------------------------------------------- no hints

FORBIDDEN = re.compile(r"bug|planted|holdout|\b(CON|NET|PERF|VIS|VAL)-\d", re.IGNORECASE)


def test_buggy_shop_gives_no_hints(servers: dict[str, LiveServer], browser: Browser) -> None:
    """The agent must find bugs by testing, not by reading hints in the HTML, scripts or CSS."""
    # No kept-alive connections: after the long crawl the server may close an idle one just as
    # it is reused ("Server disconnected without sending a response", seen once in CI).
    no_reuse = httpx.Limits(max_keepalive_connections=0)
    with httpx.Client(base_url=servers["buggy"].base_url, timeout=20, limits=no_reuse) as http:
        pages = crawl(Site("buggy", servers["buggy"].base_url, browser, http))
        assets: set[str] = set()
        for html in pages.values():
            assets.update(re.findall(r'(?:src|href)="(/(?:static|assets)/[^"]+)"', html))
        texts = {
            **pages,
            **{a: http.get(a).text for a in assets if not a.endswith((".svg", ".jpg"))},
        }
        texts["/search?q=it's (error page)"] = http.get("/search", params={"q": "it's"}).text
        http.cookies.set("cart", "1:1")
        texts["/cart (with items)"] = http.get("/cart").text
        texts["/checkout (with items)"] = http.get("/checkout").text
        assert "/static/css/site.css" in texts
        assert "/assets/store-map.js" in texts
        for where, text in texts.items():
            match = FORBIDDEN.search(text)
            assert match is None, f"{where} contains {match.group(0)!r}"
