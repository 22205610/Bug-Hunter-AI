"""Deterministic layout checks in the page (layout.js, ADR 0012): each check with positive and
negative cases, and the whole demo shop: the four planted visual bugs, nothing on the clean
shop."""

import pytest

from bughunter_agent.browser.observe import LayoutIssue, layout_issues, observe
from bughunter_agent.browser.session import BrowserSession

PIXEL = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='10'%3E"
    "%3Crect width='10' height='10'/%3E%3C/svg%3E"
)
LONG = "A rather long product name that does not fit"


async def issues_in(session: BrowserSession, shop: str, body: str) -> list[LayoutIssue]:
    page = session.page
    await page.goto(shop + "/healthz")  # same origin, so relative image URLs hit the shop
    await page.set_content(
        f"<html><body style='margin:0;font:16px sans-serif'>{body}</body></html>"
    )
    await page.wait_for_load_state("load")
    return await layout_issues(page)


def kinds(found: list[LayoutIssue]) -> list[str]:
    return [i.kind for i in found]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        # broken images
        ("<img alt='Board' src='/static/img/missing.jpg' width=50 height=50>", ["broken-image"]),
        (f"<img alt='Fine' src=\"{PIXEL}\" width=50 height=50>", []),
        ("<img alt='Hidden' src='/missing.jpg' style='display:none'>", []),
        # text over text
        (
            "<h1 style='position:absolute;top:0'>Made slowly</h1>"
            "<p style='position:absolute;top:10px;font-size:32px'>Small-batch homewares</p>",
            ["overlap"],
        ),
        ("<p>Normal <a href='#'>link inside</a> text</p><p>Next paragraph</p>", []),
        # hidden overflow is not on screen, so it overlaps nothing (LinePlan, 2026-12-08):
        # a truncated label next to a number, and the scrolled-away columns of a table
        (
            "<div style='display:flex'><p style='width:60px;overflow:hidden;"
            "text-overflow:ellipsis;white-space:nowrap'><span>Weighted moving average</span>"
            "</p><p style='width:60px'>5.3</p></div>",
            [],
        ),
        (
            "<div style='width:120px;overflow-x:auto'><table><tr><td>Production</td>"
            "<td>3,600</td><td>$359,580.00</td></tr></table></div>"
            "<p style='position:absolute;top:0;left:150px'>2,700</p>",
            [],
        ),
        (
            "<div style='width:120px;overflow:hidden'><p style='white-space:nowrap;margin:0'>"
            "Visible label over another</p></div>"
            "<p style='position:absolute;top:0;left:10px;margin:0'>Drawn on top</p>",
            ["overlap"],  # the visible part still overlaps
        ),
        ("<p style='width:80px'>Text that wraps over several lines on purpose</p>", []),
        # text cut off
        (
            f"<div style='width:80px;overflow:hidden;white-space:nowrap'>{LONG}</div>",
            ["clipped"],
        ),
        (
            f"<div style='width:80px;overflow:hidden;white-space:nowrap;"
            f"text-overflow:ellipsis'>{LONG}</div>",
            ["clipped"],
        ),
        (f"<div style='width:600px;overflow:hidden;white-space:nowrap'>{LONG}</div>", []),
        (
            "<label style='position:absolute;width:1px;height:1px;overflow:hidden;"
            "clip:rect(0,0,0,0);white-space:nowrap'>Screen-reader only label</label>",
            [],
        ),
        # unreadable text
        ("<button style='color:#f7f7f7;background:#fff'>Place order</button>", ["invisible-text"]),
        (
            "<div style='background:#222'><p style='color:#262626'>Dark on dark</p></div>",
            ["invisible-text"],
        ),
        ("<button style='color:#fff;background:#2c5e4f'>Readable</button>", []),
        (
            f"<div style='background-image:url(\"{PIXEL}\")'>"
            "<p style='color:#fff'>Over a photo</p></div>",
            [],
        ),
        ("<p style='color:#fff'>Transparent all the way down: white page</p>", ["invisible-text"]),
        # Modern colour formats (Tailwind 4 writes oklch) are read as colours, not as numbers.
        (
            "<div style='background:oklch(0.21 0.03 265)'>"
            "<p style='color:oklch(0.985 0.002 248)'>Light on dark, in oklch</p></div>",
            [],
        ),
        (
            "<div style='background:lab(15 2 -20)'>"
            "<p style='color:color(srgb 1 1 1)'>Lab</p></div>",
            [],
        ),
        (
            "<div style='background:oklch(0.99 0 0)'>"
            "<p style='color:oklch(0.97 0 0)'>Pale on pale, in oklch</p></div>",
            ["invisible-text"],
        ),
        # A panel drawn behind the text without being its parent.
        (
            "<div style='position:relative;width:400px;height:80px'>"
            "<div style='position:absolute;inset:0;background:#111'></div>"
            "<p style='position:relative;color:#fafafa'>On a panel behind</p></div>",
            [],
        ),
    ],
)
async def test_layout_checks(
    session: BrowserSession, shop: str, body: str, expected: list[str]
) -> None:
    assert kinds(await issues_in(session, shop, body)) == expected


async def test_issue_details(session: BrowserSession, shop: str) -> None:
    found = await issues_in(
        session,
        shop,
        "<main id='shop'><div class='name' style='width:80px;overflow:hidden;"
        f"white-space:nowrap'>{LONG}</div></main>",
    )
    issue = found[0]
    assert issue.selector == "main#shop > div.name"
    assert issue.text == LONG
    assert issue.detail["shown_px"] == 80
    assert issue.detail["needed_px"] > 80


async def test_layout_checks_never_break_observation(session: BrowserSession) -> None:
    await session.page.close()
    assert await layout_issues(session.page) == []


# --------------------------------------------------------------------------- demo shop

CLEAN_PAGES = [
    *("/", "/products", "/products/1", "/products/2", "/products/5", "/deals", "/about"),
    *("/contact", "/signup", "/search?q=towel", "/cart", "/checkout"),
]


async def with_cart(session: BrowserSession, base: str) -> None:
    await session.page.goto(base + "/products/1")
    await session.page.click("text=Add to cart")


async def test_the_clean_shop_has_no_layout_issues(
    clean_session: BrowserSession, clean_shop: str
) -> None:
    await with_cart(clean_session, clean_shop)
    for path in CLEAN_PAGES:
        await clean_session.page.goto(clean_shop + path)
        assert await layout_issues(clean_session.page) == [], path


@pytest.mark.parametrize(
    ("path", "kind", "selector_part"),
    [
        ("/", "overlap", "h1.hero-title"),  # VIS-1
        ("/products/2", "broken-image", "img.product-image"),  # VIS-2
        ("/checkout", "invisible-text", "button"),  # VIS-3
        ("/products", "overlap", "h3.card-title"),  # VIS-4 (holdout)
    ],
)
async def test_planted_visual_bugs_are_found(
    session: BrowserSession, shop: str, path: str, kind: str, selector_part: str
) -> None:
    await with_cart(session, shop)
    await session.page.goto(shop + path)
    found = await layout_issues(session.page)
    assert any(i.kind == kind and selector_part in i.selector for i in found), found


async def test_observe_attaches_layout_issues(session: BrowserSession, shop: str) -> None:
    await session.page.goto(shop + "/")
    snapshot = await observe(session.page, 1)
    assert [i.kind for i in snapshot.layout] == ["overlap"]
