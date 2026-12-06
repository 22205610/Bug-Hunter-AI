"""An LLM provider wrapper that removes saved login values from every request (ADR 0017).

The agent never writes the password into a prompt itself, but a page can echo what was typed:
a username in an input's value, a password in a URL after a GET form, an error message. This
is the last stop before text leaves the machine, so every string of every request passes
through the redactor. Screenshots are not changed: browsers mask password fields, and a site
that shows a password in clear text is a residual risk documented in the ADR.
"""

from dataclasses import replace

from bughunter_agent.credentials import Redactor
from bughunter_agent.llm.base import LLMProvider, LLMRequest, LLMResponse, Message


class RedactingProvider:
    def __init__(self, inner: LLMProvider, redact: Redactor) -> None:
        self.inner = inner
        self.redact = redact
        self.name = inner.name

    def clean(self, request: LLMRequest) -> LLMRequest:
        return replace(
            request,
            system=self.redact(request.system),
            messages=tuple(
                Message(m.role, self.redact(m.text), m.images) for m in request.messages
            ),
        )

    async def complete(self, request: LLMRequest) -> LLMResponse:
        return await self.inner.complete(self.clean(request))
