"""Guardrails, layer 1: check an action before it runs (agent-design §11, FR-16, NFR-11).

Layer 2 (browser-level request blocking) is in ``browser/session.py``; each layer alone stops
an action from leaving the target site or touching a payment form.
"""

import re
from urllib.parse import urljoin, urlparse

from bughunter_agent.actions import origin_of
from bughunter_agent.credentials import PASSWORD, PLACEHOLDERS, USERNAME, has_placeholder
from bughunter_agent.models import (
    Action,
    ClickAction,
    FillAction,
    NavigateAction,
    Observation,
    SelectAction,
    TypeAction,
)

DEFAULT_DENY_LIST = r"delete account|remove account|close account|unsubscribe|log ?out|sign ?out"


class Guard:
    def __init__(
        self,
        base_url: str,
        deny_list_regex: str = DEFAULT_DENY_LIST,
        *,
        login: bool = False,
    ) -> None:
        self.origin = origin_of(base_url)
        self.deny = re.compile(deny_list_regex, re.IGNORECASE) if deny_list_regex else None
        self.login = login  # a saved test account exists, so the placeholders may be typed

    def check(self, action: Action, observation: Observation) -> str | None:
        """Return why the action is blocked, or ``None`` if it may run."""
        if isinstance(action, NavigateAction):
            return self._outside(urljoin(observation.url, action.url))
        if isinstance(action, FillAction):
            # Each field gets the checks a single typed value gets.
            for item in action.fields:
                reason = self.check(
                    TypeAction(
                        element_id=item.element_id, text=item.value, reasoning=action.reasoning
                    ),
                    observation,
                )
                if reason is not None:
                    return reason
            return None
        if not isinstance(action, ClickAction | TypeAction | SelectAction):
            return None
        element = observation.element(action.element_id)
        if element is None:
            return f"unknown element {action.element_id}"
        if self.deny is not None and self.deny.search(element.label):
            return f"'{element.label}' matches the deny-list"
        form = observation.form_of(element)
        if form is not None and form.is_payment:
            return f"'{element.label}' is in a payment form"
        if isinstance(action, ClickAction) and element.href:
            return self._outside(element.href)
        if isinstance(action, TypeAction) and has_placeholder(action.text):
            return self._login_field(action.text, element.type, observation.url)
        return None

    def _login_field(self, text: str, input_type: str | None, page_url: str) -> str | None:
        """Where the saved login may go (ADR 0017): the password only into a password field,
        the username only into a field that shows what is typed, both only on the target
        site, and only as the whole text, so the value is never mixed into other input."""
        if not self.login:
            return "this project has no saved login"
        if text not in PLACEHOLDERS:
            return f"type {USERNAME} or {PASSWORD} as the whole text, nothing else"
        if origin_of(page_url) != self.origin:
            return f"the saved login is only typed on {self.origin}"
        is_password_field = (input_type or "").lower() == "password"
        if text == PASSWORD and not is_password_field:
            return f"{PASSWORD} is only typed into a password field"
        if text == USERNAME and is_password_field:
            return f"{USERNAME} is not typed into a password field"
        return None

    def _outside(self, url: str) -> str | None:
        scheme = urlparse(url).scheme
        if scheme in {"http", "https"} and origin_of(url) != self.origin:
            return f"{url} is outside {self.origin}"
        return None
