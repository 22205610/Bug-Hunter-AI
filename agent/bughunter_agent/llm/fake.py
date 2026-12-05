"""A scripted provider for tests, demos without an LLM, and fault injection (ADR 0007)."""

import json
from collections.abc import Callable, Iterable
from typing import Any

from bughunter_agent.llm.base import LLMRequest, LLMResponse

Reply = str | dict[str, Any] | Exception | Callable[[LLMRequest], str]
FINISH = json.dumps({"type": "finish", "reasoning": "The script has no more actions."})


class ScriptedProvider:
    """Returns the scripted replies in order: text, a dict (sent as JSON), an exception to raise,
    or a function of the request. When the script runs out it answers ``then``."""

    def __init__(
        self, replies: Iterable[Reply] = (), *, name: str = "scripted", then: Reply = FINISH
    ) -> None:
        self.name = name
        self._replies = list(replies)
        self._then = then
        self.requests: list[LLMRequest] = []

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        reply = self._replies.pop(0) if self._replies else self._then
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            reply = reply(request)
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return LLMResponse(text=text, provider=self.name, latency_ms=0)
