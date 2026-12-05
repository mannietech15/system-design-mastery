"""Demo: estimate a URL shortener, then test Little's Law and the "stay under 70%" rule.

SIMULATION: the arithmetic is exact, and the queues are simulated: requests arrive at random
and wait for workers, using a seeded generator. Output is the same on every run.
"""

from __future__ import annotations

import random

from capacity import Assumptions, estimate, human, simulate_servers, workers_needed

# The URL shortener from mock interview 02: 100 million new links a month.
SHORTENER = Assumptions(writes_per_day=100e6 / 30, reads_per_write=100, bytes_per_record=500,
                        retention_years=5)
REQUEST_TIME = 0.020  # seconds of work per redirect: a cache lookup plus network
POOL = 16  # workers in the pool compared with a single worker in part 3
LOADS = (0.5, 0.7, 0.8, 0.9, 0.95)  # utilizations tried in part 3
TARGET = 0.7  # the utilization to plan for at peak
REQUESTS = 50_000  # simulated requests per queue


def main() -> None:
    print("SIMULATION: the arithmetic is exact; the request queues are simulated with a seed\n")

    exact, rough = estimate(SHORTENER), estimate(SHORTENER, rough=True)
    assume = SHORTENER
    print(f"[1/3] A URL shortener: {assume.writes_per_day * 30 / 1e6:g} M new links a month, "
          f"{assume.reads_per_write:g} reads per write, {assume.bytes_per_record:g} bytes each,")
    print(f"      kept {assume.retention_years:g} years. Exact arithmetic vs rounded to one digit "
          "(a day is 100,000 s):")
    print(f"      {'':<22}{'exact':>10}{'rounded':>10}{'off by':>9}")
    rows = (("writes per second", exact.writes_per_second, rough.writes_per_second, ""),
            ("reads per second", exact.reads_per_second, rough.reads_per_second, ""),
            (f"peak reads (x{assume.peak_factor:g})", exact.peak_reads_per_second,
             rough.peak_reads_per_second, ""),
            ("storage", exact.storage_bytes, rough.storage_bytes, "B"))
    worst = 0.0
    for label, precise, shortcut, unit in rows:
        off = shortcut / precise - 1
        worst = max(worst, abs(off))
        print(f"      {label:<22}{human(precise, unit):>10}{human(shortcut, unit):>10}{off:>9.0%}")
    print()

    peak = exact.peak_reads_per_second
    needed = workers_needed(peak, REQUEST_TIME, TARGET)
    stats = simulate_servers(peak, REQUEST_TIME, needed, REQUESTS * 4, random.Random(1))
    predicted = stats.arrival_rate * stats.average_latency
    print(f"[2/3] Little's Law: at {peak:,.0f} redirects/s taking {REQUEST_TIME * 1000:.0f} ms "
          f"each, how many are in flight?")
    print(f"      predicted (rate x time): {predicted:,.1f}    "
          f"measured from {REQUESTS * 4:,} simulated requests: {stats.average_in_flight:,.1f}")
    print(f"      Workers to plan for, {TARGET:.0%} busy at peak: {peak:,.0f} x "
          f"{REQUEST_TIME:g} s / {TARGET:g} = {needed:,} (measured busy: {stats.utilization:.0%})")
    print()

    print(f"[3/3] Why {TARGET:.0%}? Average latency, as a multiple of the work itself, as "
          "workers get busier:")
    print(f"      {'busy':<8}{'1 worker':>10}{f'{POOL} workers':>13}{f'p99, {POOL} workers':>20}")
    slowdown = {}
    for load in LOADS:
        row = []
        for workers in (1, POOL):
            rate = load * workers / REQUEST_TIME  # arrivals that keep them this busy
            result = simulate_servers(rate, REQUEST_TIME, workers, REQUESTS, random.Random(2))
            row.append(result)
        slowdown[load] = row[0].average_latency / REQUEST_TIME
        print(f"      {load:<8.0%}{slowdown[load]:>9.1f}x"
              f"{row[1].average_latency / REQUEST_TIME:>12.1f}x"
              f"{row[1].p99_latency / REQUEST_TIME:>19.1f}x")
    print()
    print(f"RESULT: rounding every number to one digit changed no estimate by more than "
          f"{worst:.0%}.")
    print(f"        Little's Law predicted {predicted:,.1f} requests in flight; the simulation "
          f"measured {stats.average_in_flight:,.1f}.")
    high, low = LOADS[-1], LOADS[0]
    print(f"        One worker at {high:.0%} busy made requests take {slowdown[high]:.0f}x their "
          f"work time, at {low:.0%} only {slowdown[low]:.0f}x.")


if __name__ == "__main__":
    main()
