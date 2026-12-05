"""Unit tests: the bug switch, settings and the shop's data helpers."""

import pytest
from pydantic import ValidationError

from bughunter_demo.bugs import BUG_IDS, parse_bug_selection
from bughunter_demo.catalog import (
    PRODUCTS,
    cart_lines,
    format_money,
    parse_cart,
    search,
    serialize_cart,
)
from bughunter_demo.config import Settings

# --------------------------------------------------------------------------- bug switch


@pytest.mark.parametrize("value", ["all", "ALL", " all "])
def test_all(value: str) -> None:
    assert parse_bug_selection(value) == frozenset(BUG_IDS)


@pytest.mark.parametrize("value", ["none", "", "  ", "None"])
def test_none(value: str) -> None:
    assert parse_bug_selection(value) == frozenset()


def test_subset_is_trimmed_and_case_insensitive() -> None:
    assert parse_bug_selection(" net-2, VAL-5 ,") == {"NET-2", "VAL-5"}


def test_unknown_id_rejected() -> None:
    with pytest.raises(ValueError, match="unknown bug IDs: NET-9, XSS-1"):
        parse_bug_selection("NET-2,NET-9,XSS-1")


def test_settings_reject_unknown_id_at_startup() -> None:
    with pytest.raises(ValidationError, match="unknown bug IDs"):
        Settings(demo_bugs="NET-99")


def test_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEMO_BUGS", "CON-1,VIS-3")
    monkeypatch.setenv("DEMO_SLOW_SCALE", "0.5")
    settings = Settings()
    assert settings.enabled_bugs == {"CON-1", "VIS-3"}
    assert settings.demo_slow_scale == 0.5


def test_defaults_enable_every_bug_at_full_speed() -> None:
    settings = Settings()
    assert settings.enabled_bugs == frozenset(BUG_IDS)
    assert settings.demo_slow_scale == 1.0


@pytest.mark.parametrize("scale", [-0.1, 10.5])
def test_slow_scale_bounds(scale: float) -> None:
    with pytest.raises(ValidationError):
        Settings(demo_slow_scale=scale)


# --------------------------------------------------------------------------- catalog


@pytest.mark.parametrize(
    ("cents", "text"),
    [(0, "$0.00"), (5, "$0.05"), (1800, "$18.00"), (123456, "$1,234.56"), (-5400, "-$54.00")],
)
def test_format_money(cents: int, text: str) -> None:
    assert format_money(cents) == text


@pytest.mark.parametrize(
    ("raw", "cart"),
    [
        ("", {}),
        ("1:2|3:1", {1: 2, 3: 1}),
        ("1:-3", {1: -3}),
        ("1:0|2:1", {2: 1}),  # zero quantities are dropped
        ("99:1|abc|2:x|:|4:2", {4: 2}),  # unknown products and garbage are dropped
    ],
)
def test_parse_cart(raw: str, cart: dict[int, int]) -> None:
    assert parse_cart(raw) == cart


def test_serialize_round_trip() -> None:
    cart = {3: 1, 1: 2}
    assert serialize_cart(cart) == "1:2|3:1"
    assert parse_cart(serialize_cart(cart)) == cart
    assert serialize_cart({1: 0}) == ""


def test_cart_lines_and_total() -> None:
    lines, total = cart_lines({1: 2, 2: 1})
    assert [line["quantity"] for line in lines] == [2, 1]
    assert total == 2 * 1800 + 4500


def test_deal_price() -> None:
    assert PRODUCTS[1].deal_price_cents == 1440
    assert PRODUCTS[2].deal_price_cents == PRODUCTS[2].price_cents


@pytest.mark.parametrize(
    ("query", "ids"),
    [
        ("candle", [3]),
        ("CANDLE", [3]),
        (" walnut ", [2]),
        ("", []),
        ("teapot", []),
        ("o", [1, 2, 3, 4, 5, 6]),
    ],
)
def test_search(query: str, ids: list[int]) -> None:
    assert [p.id for p in search(query)] == ids


def test_catalog_invariants() -> None:
    """The planted bugs rely on these facts about the data."""
    assert "dimensions" not in PRODUCTS[4].specs  # NET-2
    assert PRODUCTS[3].reviews == ()  # NET-3
    assert len(PRODUCTS[5].name) > 50  # VIS-4
    assert all(p.price_cents > 0 for p in PRODUCTS.values())
