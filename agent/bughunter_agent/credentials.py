"""Logging in with a saved test account without telling the LLM the password (FR-5, ADR 0017).

The model only ever sees and writes the placeholders ``{{username}}`` and ``{{password}}``.
The executor puts the real value into the field at the very last moment, and only when the
whole typed text is one placeholder (the guard checks the field first). Everything that leaves
the browser for the LLM, the sink or a log goes through :meth:`Credentials.redact`, which
turns any real value that a page echoes back into its placeholder again.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import quote, quote_plus

USERNAME = "{{username}}"
PASSWORD = "{{password}}"  # noqa: S105 - a placeholder, not a password
PLACEHOLDERS = (USERNAME, PASSWORD)

# Shorter values are not redacted: "abc" also occurs in ordinary words, and replacing it in
# every prompt would garble them. Such a password is not a secret worth the name (ADR 0017).
MIN_REDACT_LENGTH = 4

Redactor = Callable[[str], str]


def has_placeholder(text: str) -> bool:
    return any(p in text for p in PLACEHOLDERS)


def _forms(value: str) -> set[str]:
    """The ways a value can appear in text: as typed, URL-encoded (a GET form puts it in the
    address) and JSON-escaped (in a stored payload)."""
    return {value, quote(value, safe=""), quote_plus(value), json.dumps(value)[1:-1]}


@dataclass(frozen=True)
class Credentials:
    username: str = field(repr=False)
    password: str = field(repr=False)

    def __repr__(self) -> str:
        return "Credentials(<hidden>)"

    def resolve(self, text: str) -> str:
        """The real value for a placeholder; any other text is returned as it is."""
        if text == USERNAME:
            return self.username
        if text == PASSWORD:
            return self.password
        return text

    def redact(self, text: str) -> str:
        """Replace every occurrence of the real values with their placeholders."""
        for value, placeholder in self._replacements():
            if value in text:
                text = text.replace(value, placeholder)
        return text

    def _replacements(self) -> list[tuple[str, str]]:
        pairs = [
            (form, placeholder)
            for secret, placeholder in ((self.password, PASSWORD), (self.username, USERNAME))
            if len(secret) >= MIN_REDACT_LENGTH
            for form in _forms(secret)
        ]
        # Longest first, so a password that contains the username is replaced as a whole.
        return sorted(pairs, key=lambda pair: -len(pair[0]))


def redact_tree(value: object, redact: Redactor) -> object:
    """Redact every string in a JSON-like structure (dicts, lists, tuples)."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {redact_tree(k, redact): redact_tree(v, redact) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact_tree(v, redact) for v in value]
    return value
