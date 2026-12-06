"""A client-side request limit, so a fast agent stays inside a provider's quota instead of
running into HTTP 429 (the Gemini free tier allows 15 requests per minute per model)."""

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable


class RateLimiter:
    """At most ``per_minute`` calls to ``acquire`` complete in any 60-second window; the
    others wait for the oldest call to leave the window."""

    WINDOW_S = 60.0

    def __init__(
        self,
        per_minute: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if per_minute < 1:
            raise ValueError("per_minute must be at least 1")
        self.limit = int(per_minute)
        self._clock = clock
        self._sleep = sleep
        self._starts: deque[float] = deque()
        self._lock = asyncio.Lock()
        self.waited_s = 0.0  # total time spent waiting, for statistics

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = self._clock()
                while self._starts and now - self._starts[0] >= self.WINDOW_S:
                    self._starts.popleft()
                if len(self._starts) < self.limit:
                    self._starts.append(now)
                    return
                wait = self.WINDOW_S - (now - self._starts[0])
                self.waited_s += wait
                await self._sleep(wait)
