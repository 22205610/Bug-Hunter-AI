"""Guardrails, layer 1: check an action before it runs (agent-design §11, FR-16, NFR-11).

Layer 2 (browser-level request blocking) is in ``browser/session.py``; each layer alone stops
an action from leaving the target site or touching a payment form.
"""

import re
from urllib.parse import urljoin, urlparse

from bughunter_agent.actions import origin_of
from bughunter_agent.models import (
    Action,
    ClickAction,
    NavigateAction,
    Observation,
    SelectAction,
    TypeAction,
)

DEFAULT_DENY_LIST = r"delete account|remove account|close account|unsubscribe|log ?out|sign ?out"


class Guard:
    def __init__(self, base_url: str, deny_list_regex: str = DEFAULT_DENY_LIST) -> None:
        self.origin = origin_of(base_url)
        self.deny = re.compile(deny_list_regex, re.IGNORECASE) if deny_list_regex else None

    def check(self, action: Action, observation: Observation) -> str | None:
        """Return why the action is blocked, or ``None`` if it may run."""
        if isinstance(action, NavigateAction):
            return self._outside(urljoin(observation.url, action.url))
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
        return None

    def _outside(self, url: str) -> str | None:
        scheme = urlparse(url).scheme
        if scheme in {"http", "https"} and origin_of(url) != self.origin:
            return f"{url} is outside {self.origin}"
        return None
