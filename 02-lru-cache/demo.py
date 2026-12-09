"""Demo: an LRU cache in front of a slow store.

SIMULATION: the "database" is a function that builds a value in memory. Nothing is slow for real;
we just count how often it would have been called. Output is the same on every run.
"""

from __future__ import annotations

import random

from lru_cache import LRUCache

TRACE = "A B C D E A F B G C A H".split()
KEYS = 1000
REQUESTS = 10_000
CAPACITIES = [10, 50, 100, 200]


def load_from_database(key: str) -> str:
    return f"row-{key}"  # stands in for a slow query


def read(cache: LRUCache[str, str], key: str) -> tuple[str, tuple[str, str] | None]:
    """Cache-aside: try the cache; on a miss, load from the database and store the result."""
    value = cache.get(key)
    if value is not None:
        return "hit", None
    evicted = cache.put(key, load_from_database(key))
    return "miss", evicted


def skewed_requests() -> list[str]:
    """Real traffic is lopsided: a few keys are very popular, most are rarely asked for.

    Key number n is requested with weight 1/n (a "Zipf" distribution), a common model for
    web pages, products and videos.
    """
    rng = random.Random(42)  # fixed seed, so the output matches the README exactly
    keys = [f"k{n}" for n in range(1, KEYS + 1)]
    weights = [1 / n for n in range(1, KEYS + 1)]
    return rng.choices(keys, weights=weights, k=REQUESTS)


def main() -> None:
    print("SIMULATION: an LRU cache in front of a pretend database")
    print()
    print(f"[1/2] Cache of size 5, reading: {' '.join(TRACE)}")
    print(f"      {'read':<6}{'result':<8}{'cache, most recent first':<28}evicted")
    cache: LRUCache[str, str] = LRUCache(capacity=5)
    for key in TRACE:
        result, evicted = read(cache, key)
        order = " ".join(cache.keys())
        gone = evicted[0] if evicted else ""
        print(f"      {key:<6}{result:<8}{order:<28}{gone}".rstrip())
    print(f"      hits {cache.hits}, misses {cache.misses}, hit rate {cache.hit_rate:.0%}")
    print()

    requests = skewed_requests()
    print(f"[2/2] {REQUESTS:,} requests over {KEYS:,} keys, popular keys asked for far more often")
    print(f"      {'cache size':<12}{'% of keys':>10}{'hit rate':>10}{'database reads':>16}")
    rates = {}
    for capacity in CAPACITIES:
        sized: LRUCache[str, str] = LRUCache(capacity=capacity)
        for key in requests:
            read(sized, key)
        rates[capacity] = sized.hit_rate
        print(f"      {capacity:<12}{capacity / KEYS:>10.1%}{sized.hit_rate:>10.1%}"
              f"{sized.misses:>16,}")
    print()
    print(f"RESULT: caching just {CAPACITIES[0] / KEYS:.1%} of the keys answered "
          f"{rates[CAPACITIES[0]]:.0%} of requests from memory;")
    print(f"        {CAPACITIES[-1] / KEYS:.1%} of the keys answered {rates[CAPACITIES[-1]]:.0%}. "
          "Skewed traffic is why small caches work.")


if __name__ == "__main__":
    main()
