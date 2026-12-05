"""Caching strategies: when to fill the cache, when to write through it, and stampedes.

Chapter 02 built a cache. This chapter is about *using* one in front of a database: who loads
data into it, what happens on a write, and what happens when a very popular entry expires and
thousands of requests notice at the same moment.

Reading order:
    1. Database                         - counts reads and writes, so strategies can be compared.
    2. CacheAside, WriteThrough, WriteBack - three ways to put a cache in front of it.
    3. simulate_hot_key                 - one hot entry expiring, with three defences.

Terms used below:
    cache-aside    - the app reads the cache; on a miss it loads from the database and fills the
                     cache. On a write it updates the database and deletes the cached copy.
    write-through  - every write goes to the database AND the cache, so the cache stays warm.
    write-back     - writes go only to the cache and reach the database later, in batches.
    stampede       - a hot entry expires and many requests reload it from the database at once.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass


class Database:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.reads = 0
        self.writes = 0

    def read(self, key: str) -> str | None:
        self.reads += 1
        return self.data.get(key)

    def write(self, key: str, value: str) -> None:
        self.writes += 1
        self.data[key] = value


class CacheAside:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.cache: dict[str, str] = {}
        self.hits = 0
        self.misses = 0

    @property
    def hit_rate(self) -> float:
        lookups = self.hits + self.misses
        return self.hits / lookups if lookups else 0.0

    def get(self, key: str) -> str | None:
        if key in self.cache:
            self.hits += 1
            return self.cache[key]
        self.misses += 1
        value = self.db.read(key)  # miss: load it, then keep a copy
        if value is not None:
            self.cache[key] = value
        return value

    def set(self, key: str, value: str) -> None:
        self.db.write(key, value)
        # Delete rather than update: two writers updating the cache in the wrong order could
        # leave the OLDER value cached. Deleting means the next read loads the truth.
        self.cache.pop(key, None)


class WriteThrough(CacheAside):
    def set(self, key: str, value: str) -> None:
        self.db.write(key, value)
        self.cache[key] = value  # warm immediately, even if nobody ever reads it


class WriteBack(CacheAside):
    def __init__(self, db: Database) -> None:
        super().__init__(db)
        self.dirty: set[str] = set()  # in the cache but not yet in the database

    def set(self, key: str, value: str) -> None:
        self.cache[key] = value
        self.dirty.add(key)  # ten writes to one key between flushes cost ONE database write

    def flush(self) -> int:
        for key in sorted(self.dirty):
            self.db.write(key, self.cache[key])
        flushed, self.dirty = len(self.dirty), set()
        return flushed

    def crash(self) -> int:
        """The cache node dies. Dirty entries never reached the database: they're gone."""
        lost = len(self.dirty)
        self.cache, self.dirty = {}, set()
        return lost


@dataclass
class StampedeResult:
    db_loads: int  # how many requests recomputed the value from the database
    waited: int  # how many requests had to wait for a recompute instead of getting a hit
    early_by: float  # how long before expiry the first recompute started (0 if at or after)


def simulate_hot_key(arrivals: list[float], expiry: float, recompute: float, mode: str,
                     rng: random.Random, beta: float = 1.0) -> StampedeResult:
    """One hot cache entry that expires at `expiry`; recomputing it takes `recompute` seconds.

    mode "naive":         every request that finds it expired recomputes it.
    mode "single-flight": the first one recomputes; the others wait for that one result.
    mode "xfetch":        before expiry, each request recomputes early with a probability that
                          rises as expiry nears (Vattani et al., VLDB 2015).
    """
    if mode not in ("naive", "single-flight", "xfetch"):
        raise ValueError(f"unknown mode {mode!r}")
    if recompute <= 0:
        raise ValueError("recompute must be positive")
    if beta <= 0:
        raise ValueError("beta must be positive")
    loads = waited = 0
    original_expiry, first_start = expiry, None
    lands_at = None  # when the first recompute already under way will refresh the cache
    for now in sorted(arrivals):
        if lands_at is not None and now >= lands_at:
            expiry, lands_at = math.inf, None  # fresh again: everyone after this hits
        if now < expiry:
            # Still valid. XFetch's test from the paper: recompute early if
            # now - delta * beta * ln(random()) >= expiry. ln(random()) is negative, so this
            # "pretends it's later than it is" by a random amount that's usually small.
            # random() can return exactly 0.0, where log is undefined; 1.0 (no head start)
            # is the safe stand-in, and every other draw is unchanged.
            if mode == "xfetch" and lands_at is None and \
                    now - recompute * beta * math.log(rng.random() or 1.0) >= expiry:
                loads, waited, lands_at = loads + 1, waited + 1, now + recompute
                first_start = now if first_start is None else first_start
            continue
        if mode == "single-flight" and lands_at is not None:
            waited += 1  # join the recompute already in flight instead of starting another
            continue
        loads, waited = loads + 1, waited + 1  # this request reloads from the database
        if lands_at is None:
            lands_at = now + recompute
            first_start = now if first_start is None else first_start
    early = max(0.0, original_expiry - first_start) if first_start is not None else 0.0
    return StampedeResult(loads, waited, early)
