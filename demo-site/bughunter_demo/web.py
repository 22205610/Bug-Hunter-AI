"""Shared helpers for routes: templates, the bug switch and planted delays."""

import asyncio
import hmac
import re
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from bughunter_demo.bugs import PLANTED_DELAYS
from bughunter_demo.catalog import CART_COOKIE, format_money, parse_cart
from bughunter_demo.config import Settings

PACKAGE_DIR = Path(__file__).resolve().parent
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


def settings_of(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def is_on(request: Request, bug_id: str) -> bool:
    return bug_id in settings_of(request).enabled_bugs


async def planted_delay(request: Request, bug_id: str) -> None:
    if is_on(request, bug_id):
        await asyncio.sleep(PLANTED_DELAYS[bug_id] * settings_of(request).demo_slow_scale)


SESSION_COOKIE = "pp_session"


def current_user(request: Request) -> str | None:
    """The signed-in account, from the session cookie (sessions live in memory)."""
    token = request.cookies.get(SESSION_COOKIE)
    sessions: dict[str, str] = request.app.state.sessions
    return sessions.get(token) if token else None


def login_matches(request: Request, username: str, password: str) -> bool:
    settings = settings_of(request)
    if settings.demo_password is None:
        return False
    same_user = hmac.compare_digest(username.strip().encode(), settings.demo_username.encode())
    same_password = hmac.compare_digest(
        password.encode(), settings.demo_password.get_secret_value().encode()
    )
    return same_user and same_password


def current_cart(request: Request) -> dict[int, int]:
    return parse_cart(request.cookies.get(CART_COOKIE, ""))


def _globals(request: Request) -> dict[str, Any]:
    enabled = settings_of(request).enabled_bugs
    return {
        "bug": enabled.__contains__,
        "cart_count": sum(current_cart(request).values()),
        "user": current_user(request),
        "money": format_money,
    }


templates = Jinja2Templates(directory=PACKAGE_DIR / "templates", context_processors=[_globals])


def render(request: Request, template: str, status_code: int = 200, **context: Any) -> HTMLResponse:
    return templates.TemplateResponse(request, template, context, status_code=status_code)


def valid_email(value: str) -> bool:
    return bool(EMAIL_RE.match(value.strip()))
