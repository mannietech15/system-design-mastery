"""Design a URL shortener, end to end: four chapters wired together into one service.

SIMULATION: the "servers" are objects, the "database" is a dict, and time is a number the
caller moves forward. What's real is the logic: every piece below is imported, unchanged,
from the chapter that teaches it.

The path of a request:
    client -> rate limiter (chapter 01: one token bucket per client)
        shorten:  random 7-character code (chapter 05) -> database
        redirect: cache cluster -> database, only on a cache miss
    cache cluster = several cache servers, each an LRU cache (chapter 02), and a router that
                    picks the server for each code: a hash ring (chapter 03) or hash % N.

Terms used below:
    cache server - one machine holding part of the cache. Each code lives on exactly one.
    router       - the rule that maps a code to its cache server.
    429          - the HTTP status for "too many requests"; 404 is "not found".
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Callable

# Import the chapters, never copy them. Their folders aren't packages (names start with
# digits), so each one goes on the import path. parents[2] is the repo root.
REPO = Path(__file__).resolve().parents[2]
for chapter in ("01-rate-limiter", "02-lru-cache", "03-consistent-hashing", "05-url-shortener"):
    sys.path.insert(0, str(REPO / chapter))
from consistent_hashing import HashRing, modulo_node  # noqa: E402
from lru_cache import LRUCache  # noqa: E402
from rate_limiter import TokenBucket  # noqa: E402
from url_shortener import RandomCodes, is_web_url  # noqa: E402


class RateLimited(Exception):
    """The client sent too much, too fast. A real server answers 429 with this delay."""

    def __init__(self, client: str, retry_after: float) -> None:
        super().__init__(f"{client} is rate limited; retry in {retry_after:.2f} s")
        self.retry_after = retry_after


class CacheCluster:
    """Several LRU cache servers. The router decides which server holds each code."""

    def __init__(self, servers: list[str], capacity_each: int, routing: str = "ring") -> None:
        if routing not in ("ring", "modulo"):
            raise ValueError(f"routing must be 'ring' or 'modulo', got {routing!r}")
        if not servers:
            raise ValueError("a cache cluster needs at least one server")
        self.routing = routing
        self._capacity = capacity_each
        self._servers: dict[str, LRUCache[str, str]] = {}
        self._ring = HashRing(vnodes_per_node=100)
        for server in servers:
            self.add_server(server)

    def add_server(self, name: str) -> None:
        if name in self._servers:
            # Check before touching anything: replacing the cache first would empty a live
            # server's cache and only then fail.
            raise ValueError(f"cache server {name!r} is already in the cluster")
        # A new server starts empty: every code that now routes to it is a miss at first.
        # How many codes move is the whole difference between the two routers.
        self._servers[name] = LRUCache(self._capacity)
        self._ring.add_node(name)

    def server_for(self, code: str) -> str:
        if self.routing == "ring":
            return self._ring.node_for(code)
        return modulo_node(code, list(self._servers))  # insertion order: stable for every caller

    def get(self, code: str) -> str | None:
        return self._servers[self.server_for(code)].get(code)

    def put(self, code: str, url: str) -> None:
        self._servers[self.server_for(code)].put(code, url)

    def lookups_per_server(self) -> dict[str, int]:
        return {name: cache.hits + cache.misses for name, cache in self._servers.items()}


class URLService:
    """The whole shortener: rate limiting, code generation, caching and the database."""

    def __init__(self, cache: CacheCluster, codes: RandomCodes, burst: int,
                 rate_per_second: float, clock: Callable[[], float],
                 sweep_every: int = 1000) -> None:
        if isinstance(burst, bool) or not isinstance(burst, int) or burst < 1:
            raise ValueError(f"burst must be an int >= 1, got {burst!r}")
        if (isinstance(rate_per_second, bool) or not math.isfinite(rate_per_second)
                or rate_per_second <= 0):
            raise ValueError(
                f"rate_per_second must be a finite number > 0, got {rate_per_second!r}"
            )
        if isinstance(sweep_every, bool) or not isinstance(sweep_every, int) or sweep_every < 1:
            raise ValueError(f"sweep_every must be an int >= 1, got {sweep_every!r}")
        self.cache = cache
        self.codes = codes
        self._burst, self._rate, self._clock = burst, rate_per_second, clock
        self._buckets: dict[str, TokenBucket] = {}  # one per client, created on first request
        self._last_seen: dict[str, float] = {}  # same keys as _buckets: last _admit() per client
        self._sweep_every = sweep_every
        self._requests_since_sweep = 0
        self._database: dict[str, str] = {}  # stands in for the real database: code -> URL
        self.database_reads = 0
        self.rejected = 0

    @property
    def tracked_clients(self) -> int:
        """How many clients currently have a bucket. For tests and monitoring only."""
        return len(self._buckets)

    def _admit(self, client: str) -> None:
        # The limiter runs before any other work, so a flood costs us one bucket check per
        # request instead of a database read. Real systems key this on API key or IP address.
        now = self._clock()
        bucket = self._buckets.get(client)
        if bucket is None:
            bucket = self._buckets[client] = TokenBucket(self._burst, self._rate, self._clock)
        self._last_seen[client] = now
        self._requests_since_sweep += 1
        if self._requests_since_sweep >= self._sweep_every:
            self._forget_idle_clients(now)
            self._requests_since_sweep = 0
        if not bucket.allow():
            self.rejected += 1
            raise RateLimited(client, bucket.retry_after())

    def _forget_idle_clients(self, now: float) -> None:
        # A bucket that has been idle for burst / rate seconds is already back at full
        # capacity: dropping it changes no future decision, a brand-new bucket would refill
        # to the exact same state. The client just touched above is never idle, so it's safe
        # to sweep from inside _admit without ever dropping the caller's own bucket.
        idle_after = self._burst / self._rate
        idle = [c for c, seen in self._last_seen.items() if now - seen >= idle_after]
        for client in idle:
            del self._buckets[client]
            del self._last_seen[client]

    def shorten(self, client: str, url: str) -> str:
        self._admit(client)
        if not is_web_url(url):  # chapter 05's rule: no javascript: or data: links
            raise ValueError(f"only http(s) URLs can be shortened: {url!r}")
        code = self.codes.next_code(self._database)
        self._database[code] = url
        return code

    def redirect(self, client: str, code: str) -> str:
        """The long URL for `code`. Raises KeyError (a 404) for an unknown code."""
        self._admit(client)
        url = self.cache.get(code)
        if url is not None:
            return url
        self.database_reads += 1
        url = self._database.get(code)
        if url is None:
            # Not cached: an unknown code costs a database read every time it's asked for.
            # That's why the rate limiter matters for scrapers that guess codes.
            raise KeyError(f"unknown code: {code!r}")
        self.cache.put(code, url)
        return url

    def __len__(self) -> int:
        return len(self._database)
