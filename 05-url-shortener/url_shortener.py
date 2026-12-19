"""A URL shortener: base62 codes, two ways to make them, and a cache in front of the store.

A *URL shortener* turns https://example.com/a/very/long/path into a short code like `aZ3`. It
saves the pair, and when someone opens the short link it looks the code up and redirects them.

Reading order:
    1. encode_base62 / decode_base62 - turn a number into a short string and back.
    2. SequentialCodes / RandomCodes - two ways to choose the next code.
    3. URLShortener                  - store, cache (chapter 02's LRU cache), and lookups.

Terms used below:
    base62     - writing numbers with 62 symbols (0-9, a-z, A-Z) instead of 10, so they're short
                 and safe to put in a URL.
    enumerate  - guess valid codes by walking through them in order (aaa, aab, aac, ...).
"""

from __future__ import annotations

import random
import string
import sys
from collections.abc import Collection
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

# Reuse chapter 02's cache by importing it, not copying it. Chapter folders aren't packages
# (their names start with digits), so we put that folder on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "02-lru-cache"))
from lru_cache import LRUCache  # noqa: E402  (must come after the path change above)

ALPHABET = string.digits + string.ascii_lowercase + string.ascii_uppercase
BASE = len(ALPHABET)  # 62


def encode_base62(number: int) -> str:
    if not isinstance(number, int) or isinstance(number, bool) or number < 0:  # bool subclasses int
        raise ValueError(f"number must be a whole number >= 0, got {number!r}")
    if number == 0:
        return ALPHABET[0]
    digits = []
    while number:
        number, remainder = divmod(number, BASE)
        digits.append(ALPHABET[remainder])
    return "".join(reversed(digits))  # we produced the lowest digit first


def decode_base62(code: str) -> int:
    if not code:
        raise ValueError("base62 code cannot be empty")
    number = 0
    for char in code:
        position = ALPHABET.find(char)
        if position < 0:
            raise ValueError(f"not a base62 character: {char!r}")
        number = number * BASE + position
    return number


class CodeStrategy(Protocol):
    def next_code(self, taken: Collection[str]) -> str: ...


class SequentialCodes:
    """1, 2, 3, ... in base62. Shortest possible codes, never a collision, but guessable."""

    def __init__(self) -> None:
        self._counter = 0

    def next_code(self, taken: Collection[str]) -> str:
        self._counter += 1
        return encode_base62(self._counter)


class RandomCodes:
    """A random fixed-length code. Unguessable, but two links could get the same code."""

    def __init__(self, length: int, rng: random.Random) -> None:
        if not isinstance(length, int) or isinstance(length, bool) or length < 1:
            raise ValueError(f"length must be a whole number >= 1, got {length!r}")
        self.length = length
        self._rng = rng  # injected, so tests and the demo are repeatable
        self.collisions = 0

    def next_code(self, taken: Collection[str]) -> str:
        capacity = BASE ** self.length
        if len(taken) >= capacity:
            taken_in_space = sum(
                1 for code in taken if len(code) == self.length and all(c in ALPHABET for c in code)
            )
            if taken_in_space >= capacity:
                raise LookupError(f"all {capacity} codes of length {self.length} are taken")
        while True:
            code = "".join(self._rng.choice(ALPHABET) for _ in range(self.length))
            if code not in taken:
                return code
            # Rare until the code space fills up (the "birthday problem"), but it must be
            # handled: overwriting would silently send someone else's link to your URL.
            self.collisions += 1


def is_web_url(url: str) -> bool:
    """True for an http(s) link to a site. Schemes ignore case (RFC 3986), so HTTPS:// is one.

    Refuse javascript:, data: and friends: a shortener must not become a way to disguise a
    script behind an innocent-looking link. "https://" with no site can't lead anywhere.
    """
    # Refuse, don't clean: a line break in a redirect's Location header can start a second header
    # (RFC 9110 5.5), and a space or tab makes the link ambiguous. A real space is sent as %20.
    if any(char <= " " or char == "\x7f" or char.isspace() for char in url):
        return False
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname)  # scheme: lowercased
    except ValueError:  # an unclosed "[" in an IPv6 address
        return False


class URLShortener:
    def __init__(self, codes: CodeStrategy, cache_capacity: int = 100) -> None:
        self._codes = codes
        self._store: dict[str, str] = {}  # stands in for the database: code -> long URL
        self._cache: LRUCache[str, str] = LRUCache(cache_capacity)
        self.store_reads = 0  # how often we had to go to the "database"

    def shorten(self, url: str) -> str:
        if not is_web_url(url):
            raise ValueError(f"only http(s) URLs can be shortened: {url!r}")
        code = self._codes.next_code(self._store)
        self._store[code] = url
        return code

    def resolve(self, code: str) -> str:
        """The URL for `code`. Checks the cache first; the store only on a miss."""
        url = self._cache.get(code)
        if url is not None:
            return url
        self.store_reads += 1
        url = self._store.get(code)
        if url is None:
            raise KeyError(f"unknown code: {code!r}")
        self._cache.put(code, url)
        return url

    @property
    def cache_hit_rate(self) -> float:
        return self._cache.hit_rate

    def __len__(self) -> int:
        return len(self._store)
