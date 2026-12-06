"""The LLM provider interface (agent-design §8, FR-18). Adding a provider means one class that
implements ``complete``; the agent loop does not change."""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    text: str
    images: tuple[bytes, ...] = ()


@dataclass(frozen=True)
class LLMRequest:
    system: str
    messages: tuple[Message, ...]
    json_schema: dict[str, Any] | None = None
    temperature: float = 0.2
    timeout_s: float | None = None  # None: the provider's default
    purpose: str = "plan"  # plan | visual | logic, for statistics
    # Stops a model that keeps generating (a small local model sometimes repeats itself inside
    # the JSON until the context is full: 2,192 tokens and 2 min 50 s for one step). Real
    # answers are short: 99% of 663 measured answers had at most 237 tokens. An answer cut off
    # at the limit is invalid JSON and goes through the usual repair and fallback.
    max_output_tokens: int | None = None


@dataclass(frozen=True)
class LLMResponse:
    text: str
    provider: str
    latency_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None


class LLMError(Exception):
    """Base class. ``retryable`` errors are retried with backoff before falling back."""

    retryable = True


class RateLimitError(LLMError):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ProviderUnavailableError(LLMError):
    """5xx, connection refused, DNS failure: the provider may come back."""


class ProviderTimeoutError(LLMError):
    pass


class DegenerateOutputError(LLMError):
    """The model got stuck repeating itself and the server stopped it (Ollama: "token repeat
    limit reached"). A bad answer, not an outage: the same request would loop again, so it is
    not retried and does not count against the provider; the caller treats it like invalid
    output (repair with a different prompt, then fall back)."""

    retryable = False


class NonRetryableError(LLMError):
    """400 bad request, 401/403 invalid key, 404 unknown model: retrying will not help."""

    retryable = False


@dataclass
class ProviderChainError(LLMError):
    """Every provider failed; the run ends as failed with partial results kept (FR-17)."""

    failures: dict[str, str] = field(default_factory=dict)

    def __str__(self) -> str:
        return "all LLM providers failed: " + "; ".join(
            f"{k}: {v}" for k, v in self.failures.items()
        )


class LLMProvider(Protocol):
    name: str

    async def complete(self, request: LLMRequest) -> LLMResponse: ...


def image_mime(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError("unsupported image format (expected JPEG, PNG or WebP)")


def parse_retry_after(value: str | None) -> float | None:
    """Seconds from a ``Retry-After`` header or a Google ``retryDelay`` such as ``"17s"``."""
    if not value:
        return None
    try:
        return max(0.0, float(value.strip().removesuffix("s")))
    except ValueError:
        return None
