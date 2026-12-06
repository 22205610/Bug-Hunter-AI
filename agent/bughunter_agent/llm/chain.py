"""Retry, backoff, fallback and circuit breaker over several providers (agent-design §12, FR-17).

- Up to ``max_attempts`` tries per provider for retryable errors, with full-jitter exponential
  backoff (1 s, 2 s, 4 s ... capped at ``max_delay``). ``Retry-After`` wins when it is present;
  if it asks for longer than ``max_delay`` we fall back at once instead of stalling the run.
- Non-retryable errors (bad key, unknown model) disable that provider for the rest of the run.
- After ``breaker_threshold`` failed calls in a row a provider is skipped for
  ``breaker_cooldown`` seconds, so a dead quota does not cost the full retry time on every step.
"""

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field

from bughunter_agent.llm.base import (
    DegenerateOutputError,
    LLMError,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ProviderChainError,
    RateLimitError,
)

log = logging.getLogger(__name__)


@dataclass
class ChainStats:
    calls: int = 0
    attempts: int = 0
    retries: int = 0
    fallbacks: int = 0
    failures: dict[str, int] = field(default_factory=dict)
    by_provider: dict[str, int] = field(default_factory=dict)
    latency_ms: list[int] = field(default_factory=list)


@dataclass
class _ProviderState:
    consecutive_failures: int = 0
    open_until: float = 0.0
    disabled: str | None = None


class ProviderChain:
    def __init__(
        self,
        providers: Sequence[LLMProvider],
        *,
        max_attempts: int = 3,
        base_delay: float = 1.0,
        max_delay: float = 20.0,
        breaker_threshold: int = 3,
        breaker_cooldown: float = 60.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        if not providers:
            raise ValueError("at least one LLM provider is needed")
        self.providers = list(providers)
        self.name = " -> ".join(p.name for p in self.providers)
        self.max_attempts = max_attempts
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.breaker_threshold = breaker_threshold
        self.breaker_cooldown = breaker_cooldown
        self._sleep = sleep
        self._clock = clock
        self._jitter = jitter
        self._state = {p.name: _ProviderState() for p in self.providers}
        self.stats = ChainStats()

    def backoff(self, attempt: int, retry_after: float | None) -> float | None:
        """Delay before retry number ``attempt`` (1-based); ``None`` means: do not retry."""
        if retry_after is not None:
            return retry_after if retry_after <= self.max_delay else None
        return self._jitter() * min(self.max_delay, self.base_delay * 2.0 ** (attempt - 1))

    async def aclose(self) -> None:
        """Close every provider that holds resources (HTTP clients)."""
        for provider in self.providers:
            close = getattr(provider, "aclose", None)
            if close is not None:
                await close()

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.stats.calls += 1
        failures: dict[str, str] = {}
        tried_one = False
        for provider in self.providers:
            state = self._state[provider.name]
            if state.disabled is not None:
                failures[provider.name] = f"disabled: {state.disabled}"
                continue
            if self._clock() < state.open_until:
                failures[provider.name] = "skipped: circuit open after repeated failures"
                continue
            if tried_one:
                self.stats.fallbacks += 1
                log.warning("LLM fallback to %s", provider.name)
            tried_one = True
            try:
                response = await self._call_with_retries(provider, request)
            except DegenerateOutputError:
                state.consecutive_failures = 0  # the provider answered; the answer was bad
                raise
            except LLMError as exc:
                failures[provider.name] = str(exc)
                self.stats.failures[provider.name] = self.stats.failures.get(provider.name, 0) + 1
                if not exc.retryable:
                    state.disabled = str(exc)
                else:
                    state.consecutive_failures += 1
                    if state.consecutive_failures >= self.breaker_threshold:
                        state.open_until = self._clock() + self.breaker_cooldown
                        log.warning(
                            "circuit open for %s (%.0f s)", provider.name, self.breaker_cooldown
                        )
                continue
            state.consecutive_failures = 0
            self.stats.by_provider[provider.name] = self.stats.by_provider.get(provider.name, 0) + 1
            self.stats.latency_ms.append(response.latency_ms)
            return response
        raise ProviderChainError(failures)

    async def _call_with_retries(self, provider: LLMProvider, request: LLMRequest) -> LLMResponse:
        attempt = 0
        while True:
            attempt += 1
            self.stats.attempts += 1
            try:
                return await provider.complete(request)
            except LLMError as exc:
                if not exc.retryable or attempt >= self.max_attempts:
                    raise
                retry_after = exc.retry_after if isinstance(exc, RateLimitError) else None
                delay = self.backoff(attempt, retry_after)
                if delay is None:
                    raise
                self.stats.retries += 1
                log.info("retrying %s in %.1f s after: %s", provider.name, delay, exc)
                await self._sleep(delay)
