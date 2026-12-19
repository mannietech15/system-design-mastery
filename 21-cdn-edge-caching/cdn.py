"""A CDN edge cache: serve from nearby, revalidate cheaply, and get the cache key right.

A *CDN* (content delivery network) runs caches, called *edges*, in many cities. A user talks to
the nearest edge; only when the edge doesn't have a fresh copy does it ask your server, the
*origin*. Done well, the origin sees a small fraction of the traffic and users get answers from
a few milliseconds away.

Reading order:
    1. Origin      - the real server: content, versions (ETags), and caching headers.
    2. cache_key   - which requests count as "the same thing" (the most common CDN mistake).
    3. Edge        - fresh hit, stale-while-revalidate, conditional revalidation, or full miss.

Terms used below (all standard HTTP):
    max-age                - how many seconds a response stays fresh in a cache.
    ETag                   - a version label for a response, like "v7".
    If-None-Match / 304    - "I have version v7: still current?" If yes, the origin answers
                             304 Not Modified with no body, so the edge keeps its copy.
    stale-while-revalidate - after max-age, keep serving the stale copy for a few more seconds
                             while refreshing it in the background, so nobody waits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from string import ascii_letters, digits
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urlsplit

# Every utm_* name Google documents, plus the click IDs Facebook and Google Ads add. Listed one
# by one: a startswith("utm_") test would also drop a page's own utm_region-style parameter.
TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id",
    "utm_source_platform", "utm_creative_format", "utm_marketing_tactic", "fbclid", "gclid",
}
DEFAULT_PORTS = {"http": 80, "https": 443}
UNRESERVED = frozenset(ascii_letters + digits + "-._~")  # RFC 3986 section 2.3


def _normalize_percent(path: str) -> str:
    """Same page, same spelling: %c3 -> %C3 (RFC 3986 6.2.2.1), %7E -> ~ (6.2.2.2). Only
    unreserved characters are decoded: %2F must stay encoded, or /a%2Fb would merge with /a/b."""
    def fix(match: re.Match[str]) -> str:
        char = chr(int(match.group(1), 16))
        return char if char in UNRESERVED else match.group(0).upper()
    return re.sub(r"%([0-9A-Fa-f]{2})", fix, path)


def raw_key(url: str) -> str:
    return url  # every distinct spelling of a URL is its own cache entry


@lru_cache(maxsize=100_000)  # the same URLs repeat constantly; parse each spelling once
def normalized_key(url: str) -> str:
    """Drop tracking parameters and sort the rest: same page, same key.

    keep_blank_values: `?download` is a real parameter. Dropping it would give that URL the
    same key as the plain one, and the edge would serve one response for both.

    scheme and host are case-insensitive (RFC 3986 6.2.2.1), and a port that matches the
    scheme's default is the same as no port at all (RFC 3986 6.2.3), so both are normalized
    here too: otherwise "Shop.Example" and "shop.example" would split the cache."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if ":" in host:  # IPv6: keep the brackets, or [::1]:8080 and [::1:8080] (two servers)
        host = f"[{host}]"  # would both become ::1:8080 and share one key
    netloc = host if parts.port in (None, DEFAULT_PORTS.get(scheme)) else f"{host}:{parts.port}"
    # Use surrogateescape both ways to keep non-UTF-8 bytes like %E9 and %E8 distinct.
    pairs = parse_qsl(parts.query, keep_blank_values=True, errors="surrogateescape")
    # Sort by name only. sorted() is stable, so a repeated parameter keeps its values in the
    # order sent: ?sort=price&sort=date may be a different page from ?sort=date&sort=price.
    query = sorted(((k, v) for k, v in pairs if k not in TRACKING_PARAMS),
                   key=lambda pair: pair[0])
    # An empty path means "/" for http and https (RFC 3986 6.2.3), so the bare domain and "/"
    # share a key. Only an empty path: /a and /a/ can be different pages.
    path = _normalize_percent(parts.path) or ("/" if scheme in DEFAULT_PORTS else "")
    return f"{scheme}://{netloc}{path}?{urlencode(query, errors='surrogateescape')}"


class Origin:
    def __init__(self, versions: Callable[[str, float], int], body_bytes: int,
                 max_age: float, stale_while_revalidate: float = 0.0) -> None:
        self.versions = versions  # (path, time) -> content version number
        self.body_bytes = body_bytes
        self.max_age = max_age
        self.swr = stale_while_revalidate
        self.requests = 0
        self.bytes_sent = 0

    def fetch(self, url: str, now: float, if_none_match: str | None = None) -> tuple[int, str]:
        """Returns (status, etag). A matching If-None-Match gets a 304 with no body."""
        self.requests += 1
        etag = f'"v{self.versions(urlsplit(url).path, now)}"'
        if if_none_match == etag:
            return 304, etag  # "your copy is still current": headers only, no body
        self.bytes_sent += self.body_bytes
        return 200, etag


@dataclass
class Entry:
    etag: str
    stored_at: float


class Edge:
    def __init__(self, origin: Origin, key: Callable[[str], str] = normalized_key,
                 use_etags: bool = True) -> None:
        self.origin = origin
        self.key = key
        self.use_etags = use_etags
        self.entries: dict[str, Entry] = {}
        self.outcomes: dict[str, int] = {}
        self.first_fetches = 0  # misses for keys this edge had never seen

    def get(self, url: str, now: float) -> str:
        """Serve one request. Returns how: HIT, STALE, REVALIDATED (304), or MISS."""
        key = self.key(url)
        entry = self.entries.get(key)
        age = now - entry.stored_at if entry else None
        if entry and age < self.origin.max_age:
            outcome = "HIT"
        elif entry and age < self.origin.max_age + self.origin.swr:
            outcome = "STALE"  # serve the old copy now; refresh behind the user's back
            self._refresh(url, key, entry, now)
        elif entry:
            outcome = "REVALIDATED" if self._refresh(url, key, entry, now) == 304 else "MISS"
        else:
            _, etag = self.origin.fetch(url, now)
            self.entries[key] = Entry(etag, now)
            self.first_fetches += 1
            outcome = "MISS"
        self.outcomes[outcome] = self.outcomes.get(outcome, 0) + 1
        return outcome

    def _refresh(self, url: str, key: str, entry: Entry, now: float) -> int:
        # Conditional request: send our ETag; an unchanged page costs headers, not the body.
        status, etag = self.origin.fetch(url, now, entry.etag if self.use_etags else None)
        self.entries[key] = Entry(etag, now)
        return status

    @property
    def hit_rate(self) -> float:
        total = sum(self.outcomes.values())
        served_here = self.outcomes.get("HIT", 0) + self.outcomes.get("STALE", 0)
        return served_here / total if total else 0.0
