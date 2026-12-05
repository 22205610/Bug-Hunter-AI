"""A browser session: one page, evidence collection, and browser-level guardrails (§11 layer 2)."""

import asyncio
import contextlib
import time
from collections.abc import Coroutine
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any
from urllib.parse import urlparse

from playwright.async_api import (
    Browser,
    BrowserContext,
    ConsoleMessage,
    Dialog,
    Page,
    Playwright,
    Request,
    Response,
    Route,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError

from bughunter_agent.actions import origin_of

PAYMENT_HOSTS = (
    "stripe.com",
    "stripe.network",
    "paypal.com",
    "braintreegateway.com",
    "adyen.com",
    "checkout.com",
    "squareup.com",
    "klarna.com",
)


@dataclass
class ConsoleEntry:
    type: str
    text: str
    url: str


@dataclass
class ResponseEntry:
    url: str
    status: int
    method: str
    resource_type: str


@dataclass
class FailedRequest:
    url: str
    method: str
    resource_type: str
    failure: str


@dataclass
class Evidence:
    """Everything the browser reported during one step's Act phase."""

    console: list[ConsoleEntry] = field(default_factory=list)
    page_errors: list[str] = field(default_factory=list)
    responses: list[ResponseEntry] = field(default_factory=list)
    failed_requests: list[FailedRequest] = field(default_factory=list)
    dialogs: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    navigated: bool = False
    load_ms: float | None = None
    navigation_timeout: bool = False
    elapsed_ms: float = 0.0


@dataclass
class BrowserConfig:
    base_url: str
    headless: bool = True
    viewport_width: int = 1280
    viewport_height: int = 800
    action_timeout_ms: int = 10_000
    navigation_timeout_ms: int = 15_000


class BrowserSession:
    """``async with BrowserSession(config) as session:`` gives ``session.page`` and evidence."""

    def __init__(self, config: BrowserConfig) -> None:
        self.config = config
        self.origin = origin_of(config.base_url)
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._evidence = Evidence()
        self._started = time.perf_counter()
        self._tasks: set[asyncio.Task[None]] = set()
        self._opening = False  # True while the session opens a page of its own
        self._inflight: set[Request] = set()

    @property
    def page(self) -> Page:
        if self._page is None:
            raise RuntimeError("browser session is not started")
        return self._page

    async def __aenter__(self) -> "BrowserSession":
        self._pw = await async_playwright().start()
        try:
            self._browser = await self._pw.chromium.launch(headless=self.config.headless)
            self._context = await self._browser.new_context(
                viewport={
                    "width": self.config.viewport_width,
                    "height": self.config.viewport_height,
                },
                accept_downloads=False,
            )
            self._context.set_default_timeout(self.config.action_timeout_ms)
            self._context.set_default_navigation_timeout(self.config.navigation_timeout_ms)
            await self._context.route("**/*", self._route)
            self._page = await self._context.new_page()
            self._attach(self._page)
            self._context.on("page", self._on_new_page)  # after our page exists, or it closes it
        except BaseException:
            await self.close()
            raise
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        with contextlib.suppress(PlaywrightError):
            if self._browser is not None:
                await self._browser.close()
        with contextlib.suppress(PlaywrightError):
            if self._pw is not None:
                await self._pw.stop()
        self._browser = self._pw = self._context = self._page = None

    async def settle(self, *, quiet_ms: int = 300, max_ms: int = 3_000) -> bool:
        """Wait until no request has been in flight for ``quiet_ms`` (at most ``max_ms``), so
        fetches started by an action, and errors in their callbacks, belong to this step.
        Unlike Playwright's ``networkidle`` this also waits for requests that start a moment
        after a click. Returns ``False`` if the page never went quiet (e.g. long polling)."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max_ms / 1000
        quiet_since = loop.time()
        while True:
            now = loop.time()
            if self._inflight:
                quiet_since = now
            elif now - quiet_since >= quiet_ms / 1000:
                return True
            if now >= deadline:
                return False
            await asyncio.sleep(0.025)

    async def recover(self) -> None:
        """Replace a crashed or stuck page with a fresh one on the start page."""
        if self._context is None:
            raise RuntimeError("browser session is not started")
        old = self._page
        self._inflight.clear()  # requests of the old page will never finish
        self._opening = True
        try:
            self._page = await self._context.new_page()
        finally:
            self._opening = False
        self._attach(self._page)
        if old is not None:
            with contextlib.suppress(PlaywrightError):
                await old.close()
        await self._page.goto(self.config.base_url, wait_until="load")

    # ------------------------------------------------------------------ evidence

    def start_step(self) -> None:
        """Begin collecting evidence for a new step (drops anything collected in between)."""
        self._evidence = Evidence()
        self._started = time.perf_counter()

    def finish_step(self) -> Evidence:
        evidence = self._evidence
        evidence.elapsed_ms = (time.perf_counter() - self._started) * 1000
        self._evidence = Evidence()
        return evidence

    @property
    def evidence(self) -> Evidence:
        return self._evidence

    def _attach(self, page: Page) -> None:
        page.on("console", self._on_console)
        page.on("pageerror", self._on_page_error)
        page.on("response", self._on_response)
        page.on("requestfailed", self._on_request_failed)
        page.on("request", self._on_request)
        page.on("requestfinished", self._on_request_done)
        page.on("requestfailed", self._on_request_done)
        page.on("dialog", self._on_dialog)
        page.on("framenavigated", lambda frame: self._on_navigated(page, frame))

    def _on_request(self, request: Request) -> None:
        self._inflight.add(request)

    def _on_request_done(self, request: Request) -> None:
        self._inflight.discard(request)

    def _on_console(self, message: ConsoleMessage) -> None:
        location = message.location
        self._evidence.console.append(
            ConsoleEntry(message.type, message.text, str(location.get("url", "")))
        )

    def _on_page_error(self, error: PlaywrightError) -> None:
        message = f"{error.name}: {error.message}" if error.name else error.message
        self._evidence.page_errors.append(message)

    def _on_response(self, response: Response) -> None:
        request = response.request
        self._evidence.responses.append(
            ResponseEntry(response.url, response.status, request.method, request.resource_type)
        )

    def _on_request_failed(self, request: Request) -> None:
        failure = request.failure or "failed"
        if request.url in self._evidence.blocked:
            return  # aborted by our own guardrail, not a bug in the site
        self._evidence.failed_requests.append(
            FailedRequest(request.url, request.method, request.resource_type, failure)
        )

    def _on_dialog(self, dialog: Dialog) -> None:
        self._evidence.dialogs.append(f"{dialog.type}: {dialog.message}")
        self._spawn(dialog.accept())

    def _on_navigated(self, page: Page, frame: object) -> None:
        if frame is page.main_frame:
            self._evidence.navigated = True

    def _on_new_page(self, page: Page) -> None:
        """Stay in one tab: pop-ups and target=_blank pages are closed."""
        if page is not self._page and not self._opening:
            self._evidence.blocked.append(f"new tab: {page.url}")
            self._spawn(page.close())

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ------------------------------------------------------------------ guardrails (layer 2)

    async def _route(self, route: Route) -> None:
        request = route.request
        host = (urlparse(request.url).hostname or "").lower()
        if any(host == h or host.endswith("." + h) for h in PAYMENT_HOSTS):
            self._evidence.blocked.append(request.url)
            await route.abort("blockedbyclient")
            return
        if request.is_navigation_request() and _is_main_frame(request):
            scheme = urlparse(request.url).scheme
            if scheme in {"http", "https"} and origin_of(request.url) != self.origin:
                self._evidence.blocked.append(request.url)
                # 204 cancels the navigation and keeps the current page; aborting would leave
                # the tab on Chrome's error page.
                await route.fulfill(status=204)
                return
        await route.continue_()


def _is_main_frame(request: Request) -> bool:
    try:
        return request.frame.parent_frame is None
    except PlaywrightError:  # service-worker requests have no frame
        return False
