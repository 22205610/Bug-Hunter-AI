"""Job functions executed by the worker. Test-run jobs are added in Phase 5."""

from typing import Any

from playwright.async_api import async_playwright


async def ping(ctx: dict[str, Any]) -> str:
    """Trivial job used to verify the backend -> Redis -> worker pipeline."""
    return "pong"


async def browser_check(ctx: dict[str, Any]) -> str:
    """Launch headless Chromium, render a page and return the browser version.

    Proves the worker environment (e.g. the Docker image) can actually drive a browser.
    """
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            page = await browser.new_page()
            await page.set_content("<title>bughunter</title><h1>ok</h1>")
            if await page.title() != "bughunter":
                raise RuntimeError("Chromium failed to render test content")
            return browser.version
        finally:
            await browser.close()
