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

import copy
import heapq
import math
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
    # bool subclasses int, so reject it explicitly; require finite base and cap.
    if not isinstance(attempts, int) or isinstance(attempts, bool) or attempts < 0:
        raise ValueError(f"attempts must be a whole number >= 0, got {attempts!r}")
    if isinstance(base, bool) or not math.isfinite(base) or base <= 0:
        raise ValueError(f"base must be a finite number > 0, got {base!r}")
    if isinstance(cap, bool) or not math.isfinite(cap) or cap < base:
        raise ValueError(f"cap must be a finite number >= base ({base!r}), got {cap!r}")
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
        # Reject bool, NaN, and infinity: a non-finite TTL means keys never expire.
        if isinstance(ttl_seconds, bool) or not math.isfinite(ttl_seconds) or ttl_seconds <= 0:
            raise ValueError(f"ttl_seconds must be a finite number > 0, got {ttl_seconds!r}")
        self.ttl_seconds = ttl_seconds
        self._clock = clock
        self._entries: dict[str, _Entry] = {}
        # Finished keys only, oldest start time first, so cleanup never scans live keys.
        self._finished: list[tuple[float, str]] = []
        self.replays = 0  # how many requests were answered from memory instead of re-run
        self.expiry_checks = 0  # finished keys looked at while cleaning up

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
            # A copy every time, so no caller can edit the stored answer that later retries get.
            return copy.deepcopy(entry.response)  # type: ignore[return-value]  (same call)
        # Claim the key BEFORE doing the work, so a concurrent duplicate sees "in progress"
        # instead of starting a second charge. A shallow copy is enough for the flat dicts
        # used here and keeps caller mutations from altering the stored request.
        stored_params = dict(params)
        self._entries[key] = _Entry(stored_params, None, self._clock(), done=False)
        try:
            response = operation()
        except BaseException:  # even Ctrl-C: else the key stays "in progress" forever
            del self._entries[key]  # nothing happened, so a retry may run it for real
            raise
        created_at = self._entries[key].created_at
        # Store a deep copy (a response may be nested), so editing the first response doesn't
        # change what retries get. A real service stores the serialized bytes and gets this free.
        stored = copy.deepcopy(response)
        self._entries[key] = _Entry(stored_params, stored, created_at, done=True)
        heapq.heappush(self._finished, (created_at, key))
        return response

    def _expire_old(self) -> None:
        # Keys can't be kept forever. After the TTL, a retry with an old key runs again, so the
        # TTL must be longer than any client could still be retrying.
        # Only finished keys are in the heap, so a key still being processed is never removed
        # and never blocks cleanup. Sorting by start time (not finish time) keeps each key's
        # expiry moment the same even when a slow request finishes after newer ones.
        cutoff = self._clock() - self.ttl_seconds
        while self._finished:
            self.expiry_checks += 1
            created_at, key = self._finished[0]
            if created_at > cutoff:
                break  # everything after this one started later, so none has expired
            heapq.heappop(self._finished)
            del self._entries[key]

    def __len__(self) -> int:
        return len(self._entries)
