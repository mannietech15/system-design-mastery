"""Demo: per-minute counts from phones that go offline and upload late.

SIMULATION: 40,000 taps from a seeded generator, spread over 25 minutes. Most reach the server
within 3 seconds, some within 40 seconds, and a few phones were offline (a tunnel, a flight)
and upload 2 to 15 minutes late. We count taps per minute and compare with the true counts.
Output is the same on every run.
"""

from __future__ import annotations

import random
from collections import Counter

from stream import Event, Result, WindowedCount

EVENTS, SPAN, MEASURED, MINUTE = 40_000, 1500, 1200, 60  # measure minutes 0 to 19
OFFLINE, OFFLINE_DELAY = 0.03, (120, 900)  # share of offline phones; their delay range, s
WAITS, LATENESS = (0, 5, 30, 120), (0, 120, 600, 900)  # seconds, tried in parts 2 and 3


def generate(seed: int = 23) -> list[Event]:
    rng = random.Random(seed)
    events = []
    for _ in range(EVENTS):
        happened = rng.uniform(0, SPAN)
        roll = rng.random()
        if roll < 0.85:
            delay = rng.uniform(0.1, 3)  # normal network
        elif roll < 1 - OFFLINE:
            delay = rng.uniform(3, 40)  # slow mobile network, retries
        else:
            delay = rng.uniform(*OFFLINE_DELAY)  # offline, then uploads in a batch
        events.append(Event(happened, happened + delay))
    return sorted(events, key=lambda e: e.arrival_time)  # the order the server sees them


def run(events: list[Event], **options: float | bool) -> tuple[WindowedCount, list[Result]]:
    counter = WindowedCount(MINUTE, **options)  # type: ignore[arg-type]
    results = []
    for event in events:
        results += counter.process(event)
    results += counter.flush(events[-1].arrival_time)
    return counter, [r for r in results if r.window_start < MEASURED]


def main() -> None:
    events = generate()
    truth = Counter(int(e.event_time // MINUTE) for e in events if e.event_time < MEASURED)
    total = sum(truth.values())
    print(f"SIMULATION: {EVENTS:,} taps over {SPAN // 60} minutes; {OFFLINE:.0%} of them come "
          "from phones that were offline")
    print(f"            and arrive {OFFLINE_DELAY[0] / 60:g} to {OFFLINE_DELAY[1] / 60:g} minutes "
          "late. Measured: minutes 0 to "
          f"{MEASURED // 60 - 1} ({total:,} taps)")
    print()

    _, by_arrival = run(events, use_event_time=False)
    off = {int(r.window_start // MINUTE): r.total - truth[int(r.window_start // MINUTE)]
           for r in by_arrival}
    moved = sum(1 for e in events if e.event_time < MEASURED
                and e.event_time // MINUTE != e.arrival_time // MINUTE)
    worst = max(off, key=lambda m: abs(off[m]))
    print("[1/3] Count by PROCESSING time (when each tap arrived)")
    print(f"      {moved:,} taps landed in a different minute than they happened in.")
    print(f"      worst minute: {worst}, happened {truth[worst]:,}, counted "
          f"{truth[worst] + off[worst]:,}")
    print()

    print("[2/3] Count by EVENT time. How long to wait for stragglers (max_delay)?")
    print(f"      {'wait':>6}{'first result complete':>24}{'published after':>18}{'missed':>9}")
    for delay in WAITS:
        _, results = run(events, max_delay=delay)
        counted = sum(r.total for r in results)
        latency = sum(r.emitted_at - r.window_start - MINUTE for r in results) / len(results)
        print(f"      {delay:>4} s{counted / total:>23.2%}{latency:>16.1f} s"
              f"{total - counted:>9,}")
    offline_note = " No wait catches the offline phones." if OFFLINE else ""
    print(f"      Longer waits make results more complete AND later.{offline_note}")
    print()

    print("[3/3] Wait 5 s, then accept late taps for a while (allowed lateness)")
    print(f"      {'lateness':>9}{'final counts complete':>24}{'corrections':>13}"
          f"{'missed':>9}{'minutes in memory':>19}")
    exact = False
    for lateness in LATENESS:
        counter, results = run(events, max_delay=5, allowed_lateness=lateness)
        final = {r.window_start: r.total for r in results}  # the last result per minute wins
        updates, missed = sum(r.update for r in results), total - sum(final.values())
        exact = missed == 0 and final == {m * MINUTE: n for m, n in truth.items()}
        print(f"      {lateness:>7} s{sum(final.values()) / total:>23.2%}{updates:>13,}"
              f"{missed:>9,}{counter.peak_windows:>19}")
    print()
    _, quick = run(events, max_delay=30)
    quick_pct = sum(r.total for r in quick) / total
    print(f"RESULT: counting by arrival time put {moved:,} taps in the wrong minute.")
    print(f"        Waiting 30 s made first results {quick_pct:.1%} complete; accepting "
          f"{LATENESS[-1] / 60:g} minutes of lateness")
    print(f"        made every count {'exact' if exact else 'closer'}, by publishing "
          "corrections and keeping more minutes in memory.")


if __name__ == "__main__":
    main()
