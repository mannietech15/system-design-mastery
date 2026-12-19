"""Demo: three caching strategies on one workload, a write-back crash, and a stampede.

SIMULATION: the "database" is a dict that counts reads and writes, requests come from a seeded
generator, and time is computed rather than waited for. Output is the same on every run.
Pass --seed N to see a different run, such as `python demo.py --seed 7`.
"""

from __future__ import annotations

import argparse
import random

from caching import CacheAside, Database, WriteBack, WriteThrough, simulate_hot_key

KEYS, OPS, WRITE_SHARE, FLUSH_EVERY = 500, 10_000, 0.3, 100
RATE, RECOMPUTE, TRIALS = 200, 0.2, 200
SEED = 0  # the run shown in the README; --seed N adds N to every seed below


def workload(seed: int = SEED) -> list[tuple[str, str, int]]:
    """(operation, key, n). Popularity is skewed: key k is chosen with weight 1/k."""
    rng = random.Random(3 + seed)
    keys = [f"item:{k}" for k in range(1, KEYS + 1)]
    weights = [1 / k for k in range(1, KEYS + 1)]
    chosen = rng.choices(keys, weights=weights, k=OPS)
    return [("set" if rng.random() < WRITE_SHARE else "get", key, n)
            for n, key in enumerate(chosen)]


def run(strategy_class: type, crash_at: int | None = None,
        seed: int = SEED) -> tuple[CacheAside, int]:
    db = Database()
    db.data = {f"item:{k}": "v0" for k in range(1, KEYS + 1)}
    cache = strategy_class(db)
    lost = 0
    for op, key, n in workload(seed):
        if crash_at is not None and n == crash_at:
            lost = cache.crash()
            break
        cache.set(key, f"v{n}") if op == "set" else cache.get(key)
        if isinstance(cache, WriteBack) and n % FLUSH_EVERY == FLUSH_EVERY - 1:
            cache.flush()
    if isinstance(cache, WriteBack) and crash_at is None:
        cache.flush()
    return cache, lost


def main(seed: int = SEED) -> None:
    print(f"SIMULATION: a counting in-memory database; {OPS:,} requests over {KEYS} keys, "
          f"{WRITE_SHARE:.0%} writes")
    print()

    print("[1/3] Same workload, three strategies")
    print(f"      {'strategy':<15}{'cache hit rate':>15}{'db reads':>10}{'db writes':>11}")
    results = {}
    for name, cls in (("cache-aside", CacheAside), ("write-through", WriteThrough),
                      ("write-back", WriteBack)):
        cache, _ = run(cls, seed=seed)
        results[name] = cache.db
        print(f"      {name:<15}{cache.hit_rate:>15.1%}{cache.db.reads:>10,}"
              f"{cache.db.writes:>11,}")
    print()

    _, lost = run(WriteBack, crash_at=OPS - 50, seed=seed)
    saved = 1 - results["write-back"].writes / results["write-through"].writes
    print(f"[2/3] Write-back flushes every {FLUSH_EVERY:,} requests. It cut database writes by "
          f"{saved:.0%},")
    print(f"      but when the cache node crashed 50 requests before the end, {lost} "
          "updates were lost for good.")
    print()

    totals = {mode: [0, 0, 0.0] for mode in ("naive", "single-flight", "xfetch")}
    for trial in range(TRIALS):
        rng = random.Random(trial + seed)
        arrivals, now = [], 0.0
        while now < 20:
            now += rng.expovariate(RATE)
            arrivals.append(now)
        for mode in totals:
            flights = random.Random(trial + 1 + seed)
            result = simulate_hot_key(arrivals, 10.0, RECOMPUTE, mode, flights)
            totals[mode][0] += result.db_loads
            totals[mode][1] += result.waited
            totals[mode][2] += result.early_by
    print(f"[3/3] A hot key ({RATE} requests/s) expires; recomputing it takes {RECOMPUTE} s. "
          f"Average of {TRIALS} runs:")
    print(f"      {'defence':<15}{'db loads':>9}{'requests that waited':>22}"
          f"{'refreshed early by':>20}")
    for mode, (loads, waited, early) in totals.items():
        print(f"      {mode:<15}{loads / TRIALS:>9.1f}{waited / TRIALS:>22.1f}"
              f"{early / TRIALS:>18.2f} s")
    print()
    naive, flight, xfetch = (totals[m] for m in ("naive", "single-flight", "xfetch"))
    print(f"RESULT: write-back saved {saved:.0%} of database writes and lost {lost} on a "
          "crash.")
    print(f"        When the hot key expired, naive caching sent {naive[0] / TRIALS:.0f} "
          f"reloads to the database;")
    print(f"        single-flight sent {flight[0] / TRIALS:.0f} but made "
          f"{flight[1] / TRIALS:.0f} requests wait; XFetch refreshed")
    print(f"        {xfetch[2] / TRIALS:.2f} s early and only {xfetch[1] / TRIALS:.0f} "
          "request waited.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Caching strategies, write-back crash, stampede.")
    parser.add_argument("--seed", type=int, default=SEED,
                        help=f"number added to every seed the demo uses (default {SEED})")
    main(parser.parse_args().seed)
