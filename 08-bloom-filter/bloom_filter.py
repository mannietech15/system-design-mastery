"""A Bloom filter: "definitely not here" or "probably here", in a few bits per item.

Before doing something expensive (reading a file from disk, calling another service) you often
want to ask "could this key possibly exist?". A *Bloom filter* answers that using a small array
of bits, far smaller than storing the keys themselves. The price: it sometimes says "probably
yes" for a key that was never added. That's a *false positive*. It never says "no" for a key
that was added (no *false negatives*), so a "no" lets you skip the expensive work safely.

Reading order:
    1. optimal_size     - how many bits and hash functions for n items at error rate p.
    2. BloomFilter      - add, check, and the predicted false-positive rate.

Terms used below:
    m - number of bits.   k - hash functions per item.   n - items added.
"""

from __future__ import annotations

import hashlib
import math


def optimal_size(expected_items: int, false_positive_rate: float) -> tuple[int, int]:
    """(bits, hash_count) that give `false_positive_rate` once `expected_items` are added.

    These are the standard formulas: m = -n ln(p) / (ln 2)^2 and k = (m / n) ln 2.
    """
    # Same check as the constructor: True is an int in Python, and inf or NaN would only fail
    # later inside math.ceil with a confusing message.
    whole = isinstance(expected_items, int) and not isinstance(expected_items, bool)
    if not whole or expected_items < 1:
        raise ValueError(f"expected_items must be an integer >= 1, got {expected_items!r}")
    if not 0 < false_positive_rate < 1:
        raise ValueError(f"false_positive_rate must be between 0 and 1, got {false_positive_rate}")
    bits = math.ceil(-expected_items * math.log(false_positive_rate) / math.log(2) ** 2)
    hash_count = max(1, round(bits / expected_items * math.log(2)))
    return bits, hash_count


class BloomFilter:
    def __init__(self, bits: int, hash_count: int) -> None:
        for name, value in (("bits", bits), ("hash_count", hash_count)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be an integer >= 1, got {value!r}")
        self.bits = bits
        self.hash_count = hash_count
        self.items_added = 0
        # One bit per position, packed 8 to a byte: this is where the memory saving comes from.
        self._array = bytearray((bits + 7) // 8)

    @classmethod
    def for_capacity(cls, expected_items: int, false_positive_rate: float) -> BloomFilter:
        return cls(*optimal_size(expected_items, false_positive_rate))

    def _positions(self, item: str) -> list[int]:
        # We need k independent-looking positions. Instead of k different hash functions, take
        # two 64-bit halves of one strong hash (h1, h2) and use h1 + i*h2. This "double hashing"
        # trick behaves like k hashes for a Bloom filter, at the cost of one.
        digest = hashlib.blake2b(item.encode("utf-8"), digest_size=16).digest()
        h1 = int.from_bytes(digest[:8], "big")
        step = int.from_bytes(digest[8:], "big") % self.bits
        # The step must share no factor with m. Then i*step % m differs for every i < m, so an
        # item gets min(k, m) distinct bits. A step of 0, or of 3 when m is 9, would revisit the
        # same few bits. The loop ends: two consecutive integers never share a factor.
        while math.gcd(step, self.bits) != 1:
            step += 1
        return [(h1 + i * step) % self.bits for i in range(self.hash_count)]

    def add(self, item: str) -> None:
        # Count distinct items, not calls: re-adding sets no new bit, so the filter is no
        # fuller. A new item whose bits were all set already (a false positive) is not
        # counted either, which makes the count, and the prediction, slightly low.
        new_bit = False
        for position in self._positions(item):
            byte, mask = position // 8, 1 << (position % 8)
            new_bit = new_bit or not self._array[byte] & mask
            self._array[byte] |= mask
        if new_bit:
            self.items_added += 1

    def __contains__(self, item: object) -> bool:
        """False means definitely never added. True means probably added."""
        if not isinstance(item, str):
            return False
        # Every one of the k bits must be set; a single 0 proves the item was never added.
        return all(self._array[p // 8] & (1 << (p % 8)) for p in self._positions(item))

    def predicted_false_positive_rate(self) -> float:
        """(1 - e^(-k n / m))^k: the chance all k bits of a never-added item happen to be set."""
        fill = 1 - math.exp(-self.hash_count * self.items_added / self.bits)
        return fill ** self.hash_count

    @property
    def size_bytes(self) -> int:
        return len(self._array)
