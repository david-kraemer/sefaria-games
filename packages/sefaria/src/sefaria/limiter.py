"""Async token-bucket QPM rate limiter with bounded wait and fail-fast."""

import asyncio
import dataclasses
import time
from collections.abc import Awaitable, Callable

__all__ = [
    "RateLimitError",
    "RateLimiter",
    "limiter_acquire",
    "limiter_create",
]

type ClockFn = Callable[[], float]
type SleepFn = Callable[[float], Awaitable[None]]


class RateLimitError(Exception):
    """Raised when satisfying a request would exceed the bounded wait budget."""


@dataclasses.dataclass
class RateLimiter:
    """Thin stateful handle for an amortized QPM async token bucket."""

    qpm: float
    burst: float
    max_wait_seconds: float
    tokens: float
    last_refill: float
    clock: ClockFn
    sleep: SleepFn
    lock: asyncio.Lock


def limiter_create(
    *,
    qpm: float = 60.0,
    burst: float = 5.0,
    max_wait_seconds: float = 5.0,
    clock: ClockFn | None = None,
    sleep: SleepFn | None = None,
) -> RateLimiter:
    """Create a token-bucket rate limiter enforcing an amortized QPM cap."""
    if qpm <= 0 or burst <= 0:
        raise ValueError("qpm and burst must be positive")
    if max_wait_seconds < 0:
        raise ValueError("max_wait_seconds must be non-negative")
    clock_fn = time.monotonic if clock is None else clock
    sleep_fn = asyncio.sleep if sleep is None else sleep
    return RateLimiter(
        qpm=qpm,
        burst=burst,
        max_wait_seconds=max_wait_seconds,
        tokens=burst,
        last_refill=clock_fn(),
        clock=clock_fn,
        sleep=sleep_fn,
        lock=asyncio.Lock(),
    )


async def limiter_acquire(limiter: RateLimiter, *, cost: float = 1.0) -> float:
    """Acquire tokens from the bucket, sleeping if within bounds or failing fast.

    Returns the number of seconds waited.
    """
    if cost <= 0:
        raise ValueError("cost must be positive")
    rate_per_second = limiter.qpm / 60.0
    async with limiter.lock:
        now = limiter.clock()
        elapsed = max(0.0, now - limiter.last_refill)
        limiter.tokens = min(limiter.burst, limiter.tokens + elapsed * rate_per_second)
        limiter.last_refill = now
        if limiter.tokens >= cost:
            limiter.tokens -= cost
            wait = 0.0
        else:
            deficit = cost - limiter.tokens
            wait = deficit / rate_per_second
            if wait > limiter.max_wait_seconds:
                msg = (
                    f"QPM budget exceeded (wait {wait:.2f}s > "
                    f"limit {limiter.max_wait_seconds:.2f}s)"
                )
                raise RateLimitError(msg)
            limiter.tokens -= cost
    if wait > 0.0:
        await limiter.sleep(wait)
    return wait
