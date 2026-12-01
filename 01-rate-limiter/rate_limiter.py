"""Two rate-limiting algorithms: a token bucket and a sliding window counter.

A *rate limiter* decides, for each incoming request, "allow it or reject it?" so that one
client cannot send more than a fixed number of requests per unit of time.

Reading order:
    1. TokenBucket          - allows short bursts, then a steady rate.
    2. SlidingWindowCounter - a cheap, close approximation of "at most N in any rolling window".

Terms used below:
    clock   - a function returning the current time in seconds. Injected so tests and the demo
              can use simulated time instead of real time (fast and deterministic).
    burst   - many requests arriving at almost the same moment.
    window  - a fixed-length span of time, e.g. one second, over which requests are counted.
"""

from __future__ import annotations

import time
from typing import Callable

Clock = Callable[[], float]


class TokenBucket:
    """A bucket holds up to `capacity` tokens. Each request spends one token.

    Tokens drip back in at `refill_rate` per second. An empty bucket means "reject".
    `capacity` is the largest burst you accept; `refill_rate` is the long-run average rate.
    """

    def __init__(self, capacity: int, refill_rate: float, clock: Clock = time.monotonic) -> None:
        if capacity < 1:
            raise ValueError(f"capacity must be >= 1, got {capacity}")
        if refill_rate <= 0:
            raise ValueError(f"refill_rate must be > 0, got {refill_rate}")
        self.capacity = capacity
        self.refill_rate = refill_rate
        self._clock = clock
        # Start full: a new client hasn't used anything yet, so it may burst right away.
        self._tokens = float(capacity)
        self._last_refill = clock()

    def _refill(self) -> None:
        # Refill lazily, only when someone asks, instead of with a background timer thread.
        # Elapsed time x rate gives exactly the tokens a timer would have added. No thread needed.
        now = self._clock()
        elapsed = now - self._last_refill
        # min(): an idle client must not save up more than `capacity`, or it could burst forever.
        self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_rate)
        self._last_refill = now

    def allow(self) -> bool:
        """Spend one token if one is available. Returns True if the request is allowed."""
        self._refill()
        if self._tokens >= 1:
            self._tokens -= 1
            return True
        return False

    def retry_after(self) -> float:
        """Seconds until the next token arrives (0.0 if one is available now).

        A server sends this to a rejected client in a `Retry-After` header, so the client
        waits the right amount instead of retrying in a tight loop.
        """
        self._refill()
        missing = 1 - self._tokens
        return max(0.0, missing / self.refill_rate)


class SlidingWindowCounter:
    """Allows at most about `limit` requests in any rolling window of `window_seconds`.

    Storing every request timestamp would be exact but costs memory per request. Instead we keep
    just two counters, one for the current fixed window and one for the previous one, and *estimate*
    how many of the previous window's requests still fall inside the rolling window.
    """

    def __init__(self, limit: int, window_seconds: float, clock: Clock = time.monotonic) -> None:
        if limit < 1:
            raise ValueError(f"limit must be >= 1, got {limit}")
        if window_seconds <= 0:
            raise ValueError(f"window_seconds must be > 0, got {window_seconds}")
        self.limit = limit
        self.window_seconds = window_seconds
        self._clock = clock
        self._window_index = self._index_of(clock())
        self._current_count = 0
        self._previous_count = 0

    def _index_of(self, now: float) -> int:
        # Number the fixed windows 0, 1, 2, ... ([0,1s) is window 0, [1s,2s) is window 1, ...).
        # Whole-number indexes compare exactly; comparing float start times could fail on rounding.
        return int(now // self.window_seconds)

    def _advance(self, now: float) -> None:
        index = self._index_of(now)
        if index == self._window_index:
            return
        # Moved exactly one window ahead: the current count becomes the previous one.
        # Moved further: the client was silent for a whole window, so "previous" is 0.
        self._previous_count = self._current_count if index == self._window_index + 1 else 0
        self._current_count = 0
        self._window_index = index

    def estimated_count(self) -> float:
        """Estimated requests in the rolling window that ends now."""
        now = self._clock()
        self._advance(now)
        # How far we are into the current window, from 0.0 to just under 1.0.
        progress = now / self.window_seconds - self._window_index
        # The rolling window still overlaps (1 - progress) of the previous window. We assume the
        # previous window's requests were spread evenly, so that share of them still counts.
        # This assumption is the "approximation" in this algorithm.
        return self._previous_count * (1 - progress) + self._current_count

    def allow(self) -> bool:
        """Count the request if it keeps the estimate within `limit`. True means allowed."""
        if self.estimated_count() + 1 > self.limit:
            return False
        self._current_count += 1
        return True
