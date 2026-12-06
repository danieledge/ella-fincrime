"""Rate limiting and retry timing. Clock, sleep and randomness are injected so tests need no waiting."""

from __future__ import annotations

import random
from collections.abc import Callable


class TokenBucket:
    def __init__(
        self,
        rate_per_s: float,
        burst: int,
        *,
        clock: Callable[[], float],
        sleep: Callable[[float], None],
    ) -> None:
        self._rate = rate_per_s
        self._burst = float(burst)
        self._tokens = float(burst)
        self._clock = clock
        self._sleep = sleep
        self._last = clock()

    def acquire(self) -> None:
        now = self._clock()
        self._tokens = min(self._burst, self._tokens + (now - self._last) * self._rate)
        self._last = now
        if self._tokens < 1.0:
            wait = (1.0 - self._tokens) / self._rate
            self._sleep(wait)
            self._last = self._clock()
            self._tokens = 1.0
        self._tokens -= 1.0


def backoff_delay(
    attempt: int,
    *,
    base_s: float,
    max_s: float,
    retry_after: str | None,
    rand: Callable[[], float] = random.random,  # jitter, not security
) -> float:
    """Seconds to wait before the next attempt. Retry-After wins but is capped at max_s."""
    if retry_after is not None:
        try:
            return min(max(float(retry_after), 0.0), max_s)
        except ValueError:
            pass
    return float(min(max_s, base_s * (2 ** (attempt - 1))) * (0.5 + rand() / 2))
