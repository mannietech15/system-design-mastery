"""Demo: size a Bloom filter, measure its error rate, then overfill it.

SIMULATION: the keys are generated strings; "disk reads" are counted, not performed. Output is
the same on every run.
"""

from __future__ import annotations

from bloom_filter import BloomFilter, optimal_size

CAPACITY = 20_000
TARGET = 0.01
PRESENT = [f"user:{n}" for n in range(CAPACITY)]
ABSENT = [f"visitor:{n}" for n in range(CAPACITY)]  # never added


def raw_key_bytes(keys: list[str]) -> int:
    # Just the characters of the keys: the least any exact set could store. (Real sets add
    # per-object and hash-table overhead on top, and that overhead varies by Python version.)
    return sum(len(key.encode("utf-8")) for key in keys)


def measured_false_positive_rate(bloom: BloomFilter) -> float:
    return sum(key in bloom for key in ABSENT) / len(ABSENT)


def main() -> None:
    print(f"SIMULATION: {CAPACITY:,} generated keys; disk reads are counted, not performed")
    print()

    print(f"[1/3] How big is a filter for {CAPACITY:,} keys?")
    print(f"      {'target error':<14}{'bits/key':>9}{'hashes':>8}{'size':>11}")
    for rate in (0.1, 0.01, 0.001):
        bits, hashes = optimal_size(CAPACITY, rate)
        print(f"      {rate:<14.1%}{bits / CAPACITY:>9.1f}{hashes:>8}{bits / 8 / 1024:>8.1f} KB")
    print(f"      For comparison, just the raw bytes of the keys: "
          f"{raw_key_bytes(PRESENT) / 1024:,.0f} KB, before any set overhead")
    print()

    bloom = BloomFilter.for_capacity(CAPACITY, TARGET)
    for key in PRESENT:
        bloom.add(key)
    missed = sum(key not in bloom for key in PRESENT)
    measured = measured_false_positive_rate(bloom)
    print(f"[2/3] Add {CAPACITY:,} keys to a {TARGET * 100:g}% filter, then ask about "
          f"{len(ABSENT):,} keys never added")
    print(f"      false negatives (added keys reported missing): {missed}")
    print(f"      false positives: measured {measured:.2%}, predicted "
          f"{bloom.predicted_false_positive_rate():.2%}")
    print(f"      disk reads for the {len(ABSENT):,} missing keys: "
          f"{round(measured * len(ABSENT)):,} instead of {len(ABSENT):,}")
    print()

    print("[3/3] Keep adding past the capacity it was sized for")
    print(f"      {'keys added':<14}{'measured error':>15}")
    overfilled = BloomFilter.for_capacity(CAPACITY, TARGET)
    added = 0
    rates = {}
    for multiple in (1, 2, 5):
        while added < CAPACITY * multiple:
            overfilled.add(f"extra:{added}")
            added += 1
        rates[multiple] = measured_false_positive_rate(overfilled)
        print(f"      {added:<14,}{rates[multiple]:>15.2%}")
    print()
    print(f"RESULT: {bloom.size_bytes / 1024:.1f} KB answered 'definitely not here' for "
          f"{1 - measured:.0%} of missing keys,")
    print("        with zero false negatives.")
    print(f"        Overfilled 5x, the same filter was wrong {rates[5]:.0%} of the time. "
          "Size it for your real count.")


if __name__ == "__main__":
    main()
