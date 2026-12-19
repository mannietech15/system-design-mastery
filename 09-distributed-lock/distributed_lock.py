"""A lease-based lock service, and a storage service that checks fencing tokens.

When several machines must not do the same thing at once (charge the same invoice, run the
same nightly job, write the same file), they ask a shared *lock service* for permission. Since
a machine holding a lock can crash, locks are *leases*: they expire on their own after a while.

Expiry fixes crashes but creates a worse problem: a client that is merely *paused* (a long
garbage-collection pause, a stalled VM) can wake up still believing it holds a lease that has
expired and been given to someone else. *Fencing tokens* close that gap.

Reading order:
    1. Lease            - what a client holds: owner, expiry, and a fencing token.
    2. LockService      - acquire, renew, release (and the naive release you must not use).
    3. FencedStorage    - the resource being protected; it rejects writes with old tokens.

Terms used below:
    TTL           - time to live: how long a lease lasts unless renewed.
    fencing token - a number that goes up by one on every successful acquire. Whoever holds the
                    newest lease has the highest token.
"""

from __future__ import annotations

import math

import time
from dataclasses import dataclass
from typing import Callable

Clock = Callable[[], float]


@dataclass(frozen=True)
class Lease:
    name: str
    owner: str
    token: int
    expires_at: float


class LockService:
    """One lock server, simulated in memory. Real ones replicate this state (see chapter 10)."""

    def __init__(self, clock: Clock = time.monotonic) -> None:
        self._clock = clock
        self._leases: dict[str, Lease] = {}
        self._last_token = 0  # never reset and never reused, even after a lease expires

    def _current(self, name: str) -> Lease | None:
        lease = self._leases.get(name)
        if lease is not None and lease.expires_at <= self._clock():
            del self._leases[name]  # expired: as if it was never held
            return None
        return lease

    def acquire(self, name: str, owner: str, ttl: float) -> Lease | None:
        """A new lease, or None if someone else holds an unexpired one."""
        # `not ttl > 0` so NaN fails too: a nan ttl would never expire (x <= nan is False).
        if isinstance(ttl, bool) or not math.isfinite(ttl) or ttl <= 0:
            raise ValueError(f"ttl must be > 0, got {ttl}")
        if self._current(name) is not None:
            return None
        self._last_token += 1
        lease = Lease(name, owner, self._last_token, self._clock() + ttl)
        self._leases[name] = lease
        return lease

    def renew(self, lease: Lease, ttl: float) -> Lease | None:
        """Renew with a positive TTL. None if the lease already expired or changed hands."""
        if isinstance(ttl, bool) or not math.isfinite(ttl) or ttl <= 0:
            raise ValueError(f"ttl must be > 0, got {ttl}")
        current = self._current(lease.name)
        if current is None or current.token != lease.token:
            return None
        renewed = Lease(lease.name, lease.owner, lease.token, self._clock() + ttl)
        self._leases[lease.name] = renewed
        return renewed

    def release(self, lease: Lease) -> bool:
        """Release only if this exact lease is still the current one (compare, then delete)."""
        current = self._current(lease.name)
        if current is None or current.token != lease.token:
            return False  # it expired and may belong to someone else now: don't touch it
        del self._leases[lease.name]
        return True

    def release_unchecked(self, name: str) -> None:
        """THE BUG, kept for the demo: delete the lock without checking who holds it.

        This is what "DEL lock_key" does. If your lease expired and someone else took the lock,
        this deletes *their* lock, and a third client can walk straight in.
        """
        self._leases.pop(name, None)

    def holder(self, name: str) -> str | None:
        lease = self._current(name)
        return lease.owner if lease else None


class FencedStorage:
    """A resource that remembers the highest token it has seen and refuses anything older."""

    def __init__(self, check_tokens: bool = True) -> None:
        self.check_tokens = check_tokens
        self.data: dict[str, str] = {}
        self._highest_token: dict[str, int] = {}

    def write(self, key: str, value: str, token: int) -> bool:
        if isinstance(token, bool) or not math.isfinite(token):
            raise ValueError(f"token must be a finite number, got {token!r}")
        highest = self._highest_token.get(key, 0)
        if self.check_tokens and token < highest:
            # A newer lease holder has already written: this writer's lease must have expired.
            return False
        self._highest_token[key] = max(highest, token)
        self.data[key] = value
        return True
