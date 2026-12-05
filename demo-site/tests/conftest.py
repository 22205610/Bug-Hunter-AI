"""Shared fixtures: shops on real ports with different bug switches, and a recording browser page.

* ``site`` runs a test twice: on the buggy shop (``DEMO_BUGS=all``) and the clean shop
  (``DEMO_BUGS=none``).
* ``planted_site`` (for tests marked ``@pytest.mark.planted("<ID>")``) runs a test four times:
  buggy, clean, and two half-buggy shops (odd and even bugs). ``site.expect_bug`` says whether
  that bug is switched on, so each bug is shown to appear exactly when its own switch is on,
  independent of the other bugs.
"""

import socket
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

import httpx
import pytest
import uvicorn
from playwright.sync_api import Browser, Page, Request, Response, sync_playwright

from bughunter_demo.bugs import BUG_IDS
from bughunter_demo.config import Settings
from bughunter_demo.main import create_app

# Planted delays are scaled down for tests: 4 s -> 0.8 s, 7 s -> 1.4 s, 5 s -> 1 s.
SLOW_SCALE = 0.2
MODES: dict[str, str] = {
    "buggy": "all",
    "clean": "none",
    "odd": ",".join(BUG_IDS[0::2]),
    "even": ",".join(BUG_IDS[1::2]),
}


class LiveServer:
    """Runs the shop with uvicorn in a thread, on a socket bound up front (no port race)."""

    def __init__(self, settings: Settings) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        config = uvicorn.Config(create_app(settings), log_level="critical")
        self.server = uvicorn.Server(config)
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        try:
            self.server.run(sockets=[self.sock])
        except BaseException as exc:  # including SystemExit, which uvicorn uses on failure
            self.error = exc

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        self.thread.start()
        deadline = time.monotonic() + 30
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError(f"demo server did not start: {self.error!r}")
            time.sleep(0.02)

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)
        self.sock.close()


@pytest.fixture(scope="session")
def servers() -> Iterator[dict[str, LiveServer]]:
    live = {
        mode: LiveServer(Settings(demo_bugs=bugs, demo_slow_scale=SLOW_SCALE))
        for mode, bugs in MODES.items()
    }
    for server in live.values():
        server.start()
    yield live
    for server in live.values():
        server.stop()


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@dataclass
class Recording:
    """What the browser saw: the agent's deterministic detectors use the same signals."""

    page_errors: list[str] = field(default_factory=list)
    console_errors: list[str] = field(default_factory=list)
    failed_responses: list[tuple[int, str]] = field(default_factory=list)
    failed_requests: list[str] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not (
            self.page_errors or self.console_errors or self.failed_responses or self.failed_requests
        )


@dataclass
class Site:
    mode: str
    base_url: str
    browser: Browser
    http: httpx.Client
    expect_bug: bool = False
    _pages: list[Page] = field(default_factory=list)

    @property
    def buggy(self) -> bool:
        return self.mode == "buggy"

    def url(self, path: str) -> str:
        return self.base_url + path

    def new_page(self) -> tuple[Page, Recording]:
        page = self.browser.new_page(viewport={"width": 1280, "height": 800})
        page.set_default_timeout(10_000)
        rec = Recording()
        page.on("pageerror", lambda err: rec.page_errors.append(str(err)))
        page.on(
            "console",
            lambda msg: rec.console_errors.append(msg.text) if msg.type == "error" else None,
        )

        def on_response(response: Response) -> None:
            if response.status >= 400:
                rec.failed_responses.append((response.status, response.url))

        def on_failed(request: Request) -> None:
            rec.failed_requests.append(request.url)

        page.on("response", on_response)
        page.on("requestfailed", on_failed)
        self._pages.append(page)
        return page, rec

    def open(self, path: str) -> tuple[Page, Recording]:
        page, rec = self.new_page()
        page.goto(self.url(path), wait_until="load")
        page.wait_for_load_state("networkidle")
        return page, rec

    def add_to_cart(self, page: Page, product_id: int = 1, quantity: int = 1) -> None:
        page.goto(self.url(f"/products/{product_id}"))
        page.fill("#quantity", str(quantity))
        page.click("text=Add to cart")
        page.wait_for_url("**/cart")

    def close(self) -> None:
        for page in self._pages:
            page.close()


def _site(mode: str, servers: dict[str, LiveServer], browser: Browser) -> Iterator[Site]:
    server = servers[mode]
    with httpx.Client(base_url=server.base_url, timeout=20) as http:
        s = Site(mode, server.base_url, browser, http, expect_bug=mode == "buggy")
        yield s
        s.close()


@pytest.fixture(params=["buggy", "clean"])
def site(
    request: pytest.FixtureRequest, servers: dict[str, LiveServer], browser: Browser
) -> Iterator[Site]:
    yield from _site(request.param, servers, browser)


@pytest.fixture(params=list(MODES))
def planted_site(
    request: pytest.FixtureRequest, servers: dict[str, LiveServer], browser: Browser
) -> Iterator[Site]:
    marker = request.node.get_closest_marker("planted")
    if marker is None:
        pytest.fail("planted_site needs @pytest.mark.planted(<bug ID>)")
    enabled = Settings(demo_bugs=MODES[request.param]).enabled_bugs
    for s in _site(request.param, servers, browser):
        s.expect_bug = marker.args[0] in enabled
        yield s
