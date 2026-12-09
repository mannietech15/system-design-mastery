"""Demo: shorten 1,000 URLs, attack the codes, then serve 20,000 clicks through a cache.

SIMULATION: the "database" is a dict and the "attacker" is a loop. Output is the same on every
run.
"""

from __future__ import annotations

import random

from url_shortener import (ALPHABET, BASE, RandomCodes, SequentialCodes, URLShortener,
                           decode_base62, encode_base62)

LINKS = 1000
GUESSES = 10_000
CLICKS = 20_000
CODE_LENGTH = 7


def fill(shortener: URLShortener) -> list[str]:
    return [shortener.shorten(f"https://example.com/article/{n}") for n in range(LINKS)]


def attack(shortener: URLShortener, guesses: list[str]) -> int:
    """How many guessed codes lead to someone's real link."""
    hits = 0
    for code in guesses:
        try:
            shortener.resolve(code)
            hits += 1
        except KeyError:
            pass  # a miss is the expected outcome for a guess
    return hits


def main() -> None:
    print("SIMULATION: an in-memory URL shortener, a pretend attacker, and simulated clicks")
    print()

    print("[1/3] Base62: 62 symbols per character, so codes stay short")
    for number in (61, 62, 1_000_000, BASE**CODE_LENGTH - 1):
        code = encode_base62(number)
        assert decode_base62(code) == number
        print(f"      {number:>17,} -> {code}")
    print(f"      {CODE_LENGTH} characters give {BASE**CODE_LENGTH:,} possible codes")
    print()

    sequential = URLShortener(SequentialCodes())
    seq_codes = fill(sequential)
    rng = random.Random(42)
    randomized = URLShortener(RandomCodes(CODE_LENGTH, rng))
    rand_codes = fill(randomized)
    print(f"[2/3] {LINKS:,} links shortened. An attacker who has seen ONE code tries "
          f"{GUESSES:,} others:")
    print(f"      sequential codes look like: {' '.join(seq_codes[:5])} ... {seq_codes[-1]}")
    print(f"      random codes look like:     {' '.join(rand_codes[:3])}")
    neighbours = [encode_base62(decode_base62(seq_codes[0]) + n) for n in range(1, GUESSES + 1)]
    random_guesses = ["".join(rng.choice(ALPHABET) for _ in range(CODE_LENGTH))
                      for _ in range(GUESSES)]
    seq_hits = attack(sequential, neighbours)
    rand_hits = attack(randomized, random_guesses)
    print(f"      {'codes':<14}{'strategy':<36}{'links found':>12}")
    print(f"      {'sequential':<14}{'count upward from the known code':<36}{seq_hits:>12,}")
    guess_label = f"guess random {CODE_LENGTH}-character codes"
    print(f"      {'random':<14}{guess_label:<36}{rand_hits:>12,}")
    print()

    clicks_shortener = URLShortener(SequentialCodes(), cache_capacity=50)
    codes = fill(clicks_shortener)
    click_rng = random.Random(7)
    weights = [1 / rank for rank in range(1, LINKS + 1)]  # a few links go viral
    for code in click_rng.choices(codes, weights=weights, k=CLICKS):
        clicks_shortener.resolve(code)
    reads = clicks_shortener.store_reads
    print(f"[3/3] {CLICKS:,} clicks, popular links clicked far more, LRU cache of 50 in front")
    print(f"      cache hit rate {clicks_shortener.cache_hit_rate:.1%}; database reads "
          f"{reads:,} instead of {CLICKS:,}")
    print()
    print(f"RESULT: counting upward from one known code found {seq_hits:,} of the "
          f"{LINKS - 1:,} other links;")
    print(f"        {GUESSES:,} random guesses at random codes found {rand_hits}.")
    print(f"        A 50-entry cache kept {1 - reads / CLICKS:.0%} of clicks away from the "
          "database.")


if __name__ == "__main__":
    main()
