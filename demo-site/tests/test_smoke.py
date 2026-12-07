"""The container smoke check passes on a correct shop and fails on a misconfigured one."""

import pytest
from conftest import SLOW_SCALE, LiveServer

from bughunter_demo import smoke


def test_passes_on_the_buggy_shop(
    servers: dict[str, LiveServer], capsys: pytest.CaptureFixture[str]
) -> None:
    assert smoke.main([servers["buggy"].base_url, "--scale", str(SLOW_SCALE)]) == 0
    assert "demo shop OK" in capsys.readouterr().out


def test_fails_when_bugs_are_switched_off(servers: dict[str, LiveServer]) -> None:
    errors = smoke.check(servers["clean"].base_url, SLOW_SCALE)
    assert any("/products/4: status 200" in e for e in errors)
    assert any("/search?q=it%27s: status 200" in e for e in errors)
    assert any("'href=\"/shipping-returns\"' missing" in e for e in errors)
    assert any("'card-title--one-line' missing" in e for e in errors)
    for bug_id in smoke.SLOW_PAGES:
        assert any(f"({bug_id})" in e for e in errors), bug_id


def test_fails_when_delays_are_scaled_away(
    servers: dict[str, LiveServer], capsys: pytest.CaptureFixture[str]
) -> None:
    """The shop runs at 0.2x but real speed (1.0x) is expected, as in the container."""
    assert smoke.main([servers["buggy"].base_url, "--scale", "1.0"]) == 1
    assert "(PERF-2): status 200, took" in capsys.readouterr().out


def test_fails_when_a_page_is_missing(servers: dict[str, LiveServer]) -> None:
    original = dict(smoke.MUST_LOAD)
    try:
        smoke.MUST_LOAD["/static/css/missing.css"] = "x"
        errors = smoke.check(servers["buggy"].base_url, SLOW_SCALE)
    finally:
        smoke.MUST_LOAD.clear()
        smoke.MUST_LOAD.update(original)
    assert errors == ["/static/css/missing.css: status 404, expected 200 containing 'x'"]


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://shop/", "/relative"])
def test_only_http_urls_are_fetched(url: str) -> None:
    with pytest.raises(ValueError, match="not an http"):
        smoke.fetch(url)
