"""Google Gemini via the REST ``generateContent`` API."""

import base64
from typing import Any

import httpx

from bughunter_agent.llm.base import (
    LLMRequest,
    LLMResponse,
    ProviderUnavailableError,
    image_mime,
)
from bughunter_agent.llm.http import post_json
from bughunter_agent.llm.rate import RateLimiter

# gemini-2.5-flash is "no longer available to new users" (HTTP 404, December 2026); this is
# the replacement Google names. Measured: about 3.7 s per agent step, JSON and images work.
DEFAULT_MODEL = "gemini-3.5-flash-lite"
API_BASE = "https://generativelanguage.googleapis.com/v1beta"
# The free tier allows 15 requests per minute per model; one less leaves room for the clocks
# of client and server not agreeing on where a minute starts. GEMINI_RPM changes it.
DEFAULT_REQUESTS_PER_MINUTE = 14.0


class GeminiProvider:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        *,
        base_url: str = API_BASE,
        timeout_s: float = 30.0,
        client: httpx.AsyncClient | None = None,
        requests_per_minute: float | None = DEFAULT_REQUESTS_PER_MINUTE,
    ) -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is not set")
        self.name = f"gemini:{model}"
        self.model = model
        self._key = api_key
        self._url = f"{base_url.rstrip('/')}/models/{model}:generateContent"
        self._timeout = timeout_s
        self._client = client or httpx.AsyncClient()
        self._owns_client = client is None
        self.limiter = RateLimiter(requests_per_minute) if requests_per_minute else None

    def build_body(self, request: LLMRequest) -> dict[str, Any]:
        contents = []
        for message in request.messages:
            parts: list[dict[str, Any]] = [{"text": message.text}]
            parts += [
                {
                    "inlineData": {
                        "mimeType": image_mime(img),
                        "data": base64.b64encode(img).decode(),
                    }
                }
                for img in message.images
            ]
            contents.append(
                {"role": "model" if message.role == "assistant" else "user", "parts": parts}
            )
        # max_output_tokens is not passed on: Gemini's thinking models count thinking tokens against
        # maxOutputTokens, so a limit sized for the answer could cut the answer off. To be
        # measured with a key before it is used.
        config: dict[str, Any] = {"temperature": request.temperature}
        if request.json_schema is not None:
            # JSON mode; the schema itself is in the prompt and enforced by our validator, which
            # is stricter than the subset of JSON Schema that constrained decoding supports.
            config["responseMimeType"] = "application/json"
        return {
            "systemInstruction": {"parts": [{"text": request.system}]},
            "contents": contents,
            "generationConfig": config,
        }

    async def complete(self, request: LLMRequest) -> LLMResponse:
        if self.limiter is not None:
            await self.limiter.acquire()
        data, latency = await post_json(
            self._client,
            self._url,
            self.build_body(request),
            {"x-goog-api-key": self._key},
            request.timeout_s or self._timeout,
            self.name,
        )
        try:
            candidate = data["candidates"][0]
            text = "".join(part.get("text", "") for part in candidate["content"]["parts"])
        except (KeyError, IndexError, TypeError) as exc:
            reason = data.get("promptFeedback", {}).get("blockReason") or "no candidates"
            raise ProviderUnavailableError(f"{self.name}: empty answer ({reason})") from exc
        usage = data.get("usageMetadata", {})
        return LLMResponse(
            text=text,
            provider=self.name,
            latency_ms=latency,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
        )

    async def aclose(self) -> None:
        """Close the HTTP client if this provider created it."""
        if self._owns_client:
            await self._client.aclose()
