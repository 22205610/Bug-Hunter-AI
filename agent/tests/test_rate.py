"""The client-side request limit (Gemini free tier: 15 requests per minute)."""

import asyncio

import pytest

from bughunter_agent.llm.rate import RateLimiter


class FakeTime:
    """A clock that only moves when the limiter sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def limiter(per_minute: float, time: FakeTime) -> RateLimiter:
    return RateLimiter(per_minute, clock=time.clock, sleep=time.sleep)


async def test_calls_within_the_limit_do_not_wait() -> None:
    time = FakeTime()
    rate = limiter(3, time)
    for _ in range(3):
        await rate.acquire()
    assert time.sleeps == []


async def test_a_call_over_the_limit_waits_for_the_oldest_to_leave_the_window() -> None:
    time = FakeTime()
    rate = limiter(2, time)
    await rate.acquire()  # t = 0
    time.now += 10
    await rate.acquire()  # t = 10
    time.now += 5
    await rate.acquire()  # t = 15: must wait until t = 60
    assert time.sleeps == [45.0]
    assert rate.waited_s == 45.0
    await rate.acquire()  # t = 60: the call at t = 10 leaves the window at t = 70
    assert time.sleeps == [45.0, 10.0]


async def test_never_more_than_the_limit_in_any_minute() -> None:
    time = FakeTime()
    rate = limiter(14, time)
    starts = []
    for _ in range(50):
        await rate.acquire()
        starts.append(time.now)
        time.now += 1.5  # an agent step takes a little time
    for i, start in enumerate(starts):
        assert sum(start <= s < start + 60 for s in starts[i:]) <= 14


async def test_concurrent_callers_share_the_limit() -> None:
    time = FakeTime()
    rate = limiter(2, time)
    await asyncio.gather(*(rate.acquire() for _ in range(4)))
    assert time.sleeps == [60.0]  # two at once, then two a minute later


def test_a_limit_below_one_is_refused() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        RateLimiter(0.5)
