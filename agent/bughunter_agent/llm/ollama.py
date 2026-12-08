"""Ollama via its REST ``/api/chat`` endpoint (ADR 0002: local, private fallback)."""

import base64
from typing import Any

import httpx

from bughunter_agent.llm.base import (
    DegenerateOutputError,
    LLMRequest,
    LLMResponse,
    NonRetryableError,
    ProviderUnavailableError,
)
from bughunter_agent.llm.http import post_json

DEFAULT_MODEL = "gemma3:4b"
# Ollama's own default context (4096 tokens on a small machine) is too short for a page with
# many elements: on a real site the step prompt reached 4,448 tokens and Ollama refused it.
DEFAULT_CONTEXT_TOKENS = 8192


class OllamaProvider:
    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = DEFAULT_MODEL,
        *,
        timeout_s: float = 90.0,  # the first call loads the model into memory
        keep_alive: str = "15m",
        context_tokens: int = DEFAULT_CONTEXT_TOKENS,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.name = f"ollama:{model}"
        self.model = model
        self._url = base_url.rstrip("/") + "/api/chat"
        self._timeout = timeout_s
        self._keep_alive = keep_alive
        self._context_tokens = context_tokens
        self._client = client or httpx.AsyncClient()
        self._owns_client = client is None

    def build_body(self, request: LLMRequest) -> dict[str, Any]:
        messages: list[dict[str, Any]] = [{"role": "system", "content": request.system}]
        for message in request.messages:
            item: dict[str, Any] = {"role": message.role, "content": message.text}
            if message.images:
                item["images"] = [base64.b64encode(img).decode() for img in message.images]
            messages.append(item)
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": self._keep_alive,
            "options": {"temperature": request.temperature, "num_ctx": self._context_tokens},
        }
        if request.max_output_tokens is not None:
            body["options"]["num_predict"] = request.max_output_tokens
        if request.json_schema is not None:
            body["format"] = request.json_schema
        return body

    async def complete(self, request: LLMRequest) -> LLMResponse:
        try:
            data, latency = await post_json(
                self._client,
                self._url,
                self.build_body(request),
                {},
                request.timeout_s or self._timeout,
                self.name,
            )
        except ProviderUnavailableError as exc:
            if "token repeat limit" in str(exc):  # Ollama stopped a looping answer
                raise DegenerateOutputError(str(exc)) from exc
            raise
        except NonRetryableError as exc:
            if "not found" in str(exc):
                raise NonRetryableError(f"{exc} (run: ollama pull {self.model})") from exc
            raise
        try:
            text = str(data["message"]["content"])
        except (KeyError, TypeError) as exc:
            raise ProviderUnavailableError(
                f"{self.name}: unexpected answer {str(data)[:120]}"
            ) from exc
        return LLMResponse(
            text=text,
            provider=self.name,
            latency_ms=latency,
            input_tokens=data.get("prompt_eval_count"),
            output_tokens=data.get("eval_count"),
        )

    async def aclose(self) -> None:
        """Close the HTTP client if this provider created it."""
        if self._owns_client:
            await self._client.aclose()
