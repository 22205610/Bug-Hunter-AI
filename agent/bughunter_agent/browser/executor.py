"""Execute one action with Playwright (agent-design §5, FR-14). Never raises for page problems:
every failure becomes an ``ActResult`` with outcome ``failed``."""

import contextlib
import time
from dataclasses import dataclass
from urllib.parse import urljoin

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from bughunter_agent.browser.observe import observe
from bughunter_agent.browser.session import BrowserSession
from bughunter_agent.credentials import Credentials
from bughunter_agent.models import (
    Action,
    BackAction,
    ClickAction,
    FillAction,
    FinishAction,
    NavigateAction,
    ScrollAction,
    SelectAction,
    StepOutcome,
    TypeAction,
)

SETTLE_MS = 3_000  # at most this long for fetch/XHR calls started by an action


@dataclass
class ActResult:
    outcome: StepOutcome
    error: str | None = None
    duration_ms: int = 0


class ElementGoneError(Exception):
    pass


async def _locate(page: Page, element_id: str, step: int) -> Locator:
    locator = page.locator(f'[data-bh-id="{element_id}"]')
    if await locator.count() == 0:
        # The page re-rendered since Observe: re-tag and try once more (ADR 0005).
        await observe(page, step)
        locator = page.locator(f'[data-bh-id="{element_id}"]')
        if await locator.count() == 0:
            raise ElementGoneError(f"element {element_id} is no longer on the page")
    return locator.first


async def _measure_load(page: Page) -> float | None:
    with contextlib.suppress(PlaywrightError):
        value = await page.evaluate(
            "() => { const n = performance.getEntriesByType('navigation')[0];"
            " return n && n.loadEventEnd > 0 ? n.loadEventEnd : null; }"
        )
        return float(value) if value is not None else None
    return None


async def execute(
    session: BrowserSession,
    action: Action,
    step: int,
    credentials: Credentials | None = None,
) -> ActResult:
    """Run *action*. With *credentials*, a typed ``{{username}}``/``{{password}}`` becomes the
    real value here and nowhere else (ADR 0017); the guard has already checked the field."""
    page = session.page
    cfg = session.config
    start = time.perf_counter()
    try:
        await _run(page, action, step, cfg.navigation_timeout_ms, credentials)
        if session.evidence.navigated:
            try:
                await page.wait_for_load_state("load", timeout=cfg.navigation_timeout_ms)
            except PlaywrightTimeoutError:
                session.evidence.navigation_timeout = True
                raise
            session.evidence.load_ms = await _measure_load(page)
        await session.settle(max_ms=SETTLE_MS)
        outcome, error = StepOutcome.SUCCESS, None
    except PlaywrightTimeoutError as exc:
        if isinstance(action, NavigateAction | BackAction) or session.evidence.navigated:
            session.evidence.navigation_timeout = True
        outcome, error = StepOutcome.FAILED, _first_line(exc, credentials)
    except (PlaywrightError, ElementGoneError) as exc:
        outcome, error = StepOutcome.FAILED, _first_line(exc, credentials)
    return ActResult(outcome, error, int((time.perf_counter() - start) * 1000))


async def _run(
    page: Page,
    action: Action,
    step: int,
    nav_timeout: int,
    credentials: Credentials | None = None,
) -> None:
    match action:
        case ClickAction():
            await (await _locate(page, action.element_id, step)).click()
        case TypeAction():
            locator = await _locate(page, action.element_id, step)
            await locator.fill(credentials.resolve(action.text) if credentials else action.text)
            if action.submit:
                await _submit(locator)
        case FillAction():
            last: Locator | None = None
            for item in action.fields:
                last = await _locate(page, item.element_id, step)
                await _set(last, credentials.resolve(item.value) if credentials else item.value)
            if action.submit and last is not None:
                await _submit(last)
        case SelectAction():
            await (await _locate(page, action.element_id, step)).select_option(label=action.option)
        case NavigateAction():
            await page.goto(urljoin(page.url, action.url), wait_until="load", timeout=nav_timeout)
        case BackAction():
            await page.go_back(wait_until="load", timeout=nav_timeout)
        case ScrollAction():
            height = (page.viewport_size or {"height": 800})["height"]
            await page.mouse.wheel(0, 0.8 * height * (1 if action.direction == "down" else -1))
            await page.wait_for_timeout(300)
        case FinishAction():
            pass


# The field's form: its own submit button if it has one (a person clicks it, and scripts may
# listen to that click), else the form submitted as the browser would. ``requestSubmit`` runs
# the browser's own validation, like a click. ``null``: the field is not in a form.
SUBMIT_JS = """el => {
  const form = el.form || el.closest('form');
  if (!form) return null;
  const button = form.querySelector(
    'button[type=submit], input[type=submit], input[type=image], button:not([type])');
  if (button && !button.disabled) { button.click(); return 'button'; }
  form.requestSubmit();
  return 'form';
}"""


async def _submit(field: Locator) -> None:
    """Submit the form ``field`` belongs to. Enter submits a one-line field, but in a
    multi-line text box it only adds a new line, so forms are submitted through the form."""
    if await field.evaluate(SUBMIT_JS) is None:
        await field.press("Enter")  # not in a form: Enter is all a user could do


async def _set(field: Locator, value: str) -> None:
    """Put ``value`` into the field as a user would: choose an option, tick or untick a
    box, or type the text."""
    kind = await field.evaluate(
        "el => el.tagName === 'SELECT' ? 'select'"
        " : (el.type === 'checkbox' || el.type === 'radio') ? 'check' : 'text'"
    )
    if kind == "select":
        await field.select_option(label=value)
    elif kind == "check":
        await field.set_checked(value.strip().lower() == "true")
    else:
        await field.fill(value)


def _first_line(exc: BaseException, credentials: Credentials | None = None) -> str:
    # Playwright's message can quote what was typed: redact before cutting to length, so a
    # value is never cut in half and left unrecognised.
    text = str(exc).strip()
    if credentials is not None:
        text = credentials.redact(text)
    return (text.splitlines() or [type(exc).__name__])[0][:300]
