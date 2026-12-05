"""Safe retries: exponential backoff with jitter, and idempotency keys on the server.

Networks lose messages. When a request times out, the client can't know whether the server
never got it or did the work and the *reply* got lost. Retrying is the only way forward, but
retrying a payment can charge a card twice. Two tools make retries safe:

    - an *idempotency key*: a unique ID the client attaches to one logical operation. The
      server remembers each key's result; a retry with the same key gets the stored result
      instead of doing the work again.
    - *backoff with jitter*: wait longer after each failed attempt, by a random amount, so a
      crowd of clients doesn't retry in lockstep and knock the server over again.

Reading order:
    1. backoff_delays    - how long to wait before each retry.
    2. IdempotencyStore  - run an operation at most once per key; replay its result after that.

Terms used below:
    idempotent - doing it twice has the same effect as doing it once.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Callable, TypeVar

Clock = Callable[[], float]
R = TypeVar("R")


def backoff_delays(attempts: int, base: float, cap: float, jitter: bool,
                   rng: random.Random) -> list[float]:
    """Seconds to wait before retries 1..attempts: base*2^n capped, optionally randomized.

    With jitter, each wait is a random point between 0 and that ceiling ("full jitter"), so
    clients that failed at the same moment come back at different moments.
    """
    if attempts < 0 or base <= 0 or cap < base:
        raise ValueError("need attempts >= 0, base > 0 and cap >= base")
    delays = []
    # Grow the ceiling incrementally and stop at cap; computing `base * 2 ** attempt`
    # overflows float conversion once `2 ** attempt` exceeds float range (> 1,023).
    ceiling = base
    for _ in range(attempts):
        delays.append(rng.uniform(0, ceiling) if jitter else ceiling)
        ceiling = min(cap, ceiling * 2)
    return delays


class IdempotencyConflict(Exception):
    """The key is being processed right now, or was used with different parameters."""


@dataclass
class _Entry:
    params: dict[str, object]
    response: object | None
    created_at: float
    done: bool


class IdempotencyStore:
    def __init__(self, ttl_seconds: float, clock: Clock = time.monotonic) -> None:
        if ttl_seconds <= 0:
            raise ValueError(f"ttl_seconds must be > 0, got {ttl_seconds}")
        self.ttl_seconds = ttl_seconds
        self._clock = clock
        self._entries: dict[str, _Entry] = {}
        self.replays = 0  # how many requests were answered from memory instead of re-run

    def handle(self, key: str, params: dict[str, object], operation: Callable[[], R]) -> R:
        """Run `operation` once for `key`; later calls with the same key get the same result."""
        if not key:
            raise ValueError("an idempotency key is required")
        self._expire_old()
        entry = self._entries.get(key)
        if entry is not None:
            if entry.params != params:
                # Same key, different request: a client bug. Guessing which one they meant
                # could charge the wrong amount, so refuse.
                raise IdempotencyConflict(f"key {key!r} was used with different parameters")
            if not entry.done:
                raise IdempotencyConflict(f"key {key!r} is still being processed")
            self.replays += 1
            return entry.response  # type: ignore[return-value]  (stored from this same call)
        # Claim the key BEFORE doing the work, so a concurrent duplicate sees "in progress"
        # instead of starting a second charge.
        self._entries[key] = _Entry(params, None, self._clock(), done=False)
        try:
            response = operation()
        except BaseException:  # even Ctrl-C: else the key stays "in progress" forever
            del self._entries[key]  # nothing happened, so a retry may run it for real
            raise
        self._entries[key] = _Entry(params, response, self._entries[key].created_at, done=True)
        return response

    def _expire_old(self) -> None:
        # Keys can't be kept forever. After the TTL, a retry with an old key runs again, so the
        # TTL must be longer than any client could still be retrying.
        cutoff = self._clock() - self.ttl_seconds
        for key in [k for k, e in self._entries.items() if e.done and e.created_at <= cutoff]:
            del self._entries[key]

    def __len__(self) -> int:
        return len(self._entries)
