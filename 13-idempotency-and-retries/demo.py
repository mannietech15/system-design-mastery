"""Demo: lost responses that cause double charges, and retry storms that cause outages.

SIMULATION: no network and no real payments. The "payment service" is a counter, a lost
response is a coin flip from a seeded generator, and retry timing is computed, not slept.
Output is the same on every run.
"""

from __future__ import annotations

import random
from collections import Counter

from idempotency import IdempotencyConflict, IdempotencyStore, backoff_delays

PAYMENTS = 1000
LOSS_RATE = 0.2  # chance the reply is lost AFTER the charge succeeded
MAX_ATTEMPTS = 4
CLIENTS = 1000
RETRIES, BASE, CAP = 3, 0.1, 2.0  # per client in part 3; seconds


class SimulatedClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def run_payments(use_keys: bool) -> tuple[int, int]:
    """Returns (customers charged more than once, total charges made)."""
    rng = random.Random(1)
    store = IdempotencyStore(ttl_seconds=86_400, clock=SimulatedClock())
    charges: Counter[str] = Counter()
    for order in range(PAYMENTS):
        customer = f"customer-{order}"

        def charge() -> str:
            charges[customer] += 1  # the money really moves here
            return f"receipt-{order}"

        for _ in range(MAX_ATTEMPTS):
            if use_keys:
                store.handle(f"order-{order}", {"amount": 50}, charge)
            else:
                charge()
            if rng.random() >= LOSS_RATE:
                break  # the client got the reply: done. Otherwise it times out and retries.
    double = sum(1 for count in charges.values() if count > 1)
    return double, sum(charges.values())


def busiest_10ms(arrival_times: list[float]) -> int:
    # A server feels load per millisecond, not per second: count requests per 10 ms slot.
    return max(Counter(int(t * 100) for t in arrival_times).values())


def main() -> None:
    print(f"SIMULATION: {PAYMENTS:,} payments; {LOSS_RATE:.0%} of replies are lost after the "
          "charge succeeds; clients retry")
    print()

    print(f"[1/3] Client retries until it hears back (up to {MAX_ATTEMPTS} attempts)")
    print(f"      {'':<24}{'charged twice or more':>23}{'total charges':>15}")
    for label, use_keys in (("no idempotency key", False), ("with idempotency key", True)):
        double, total = run_payments(use_keys)
        print(f"      {label:<24}{double:>23,}{total:>15,}")
    print()

    store = IdempotencyStore(ttl_seconds=86_400, clock=SimulatedClock())
    store.handle("order-42", {"amount": 50}, lambda: "receipt-42")
    replay = store.handle("order-42", {"amount": 50}, lambda: "receipt-NEW")
    try:
        store.handle("order-42", {"amount": 5000}, lambda: "receipt-??")
        reused = "accepted"
    except IdempotencyConflict:
        reused = "rejected"
    print("[2/3] The same key again:")
    print(f"      same parameters      -> {replay!r} (stored result replayed, nothing re-run)")
    print(f"      different parameters -> {reused} (a client bug; guessing could charge $5,000)")
    print()

    rng = random.Random(3)
    print(f"[3/3] A blip: {CLIENTS:,} clients fail at the same moment and each retry {RETRIES} "
          f"times (base {BASE:g} s, cap {CAP:g} s)")
    print(f"      {'backoff':<22}{'total retries':>14}{'busiest 10 ms window':>23}")
    peaks = {}
    for label, jitter in (("exponential", False), ("exponential + jitter", True)):
        arrivals = []
        for _ in range(CLIENTS):
            elapsed = 0.0
            for delay in backoff_delays(RETRIES, base=BASE, cap=CAP, jitter=jitter, rng=rng):
                elapsed += delay
                arrivals.append(elapsed)
        peaks[jitter] = busiest_10ms(arrivals)
        print(f"      {label:<22}{len(arrivals):>14,}{peaks[jitter]:>14,} requests")
    print()
    print("RESULT: without keys, lost replies turned retries into double charges; with keys,")
    print("        every customer paid once. Without jitter, every client retried in the same")
    print(f"        10 ms ({peaks[False]:,} requests). Jitter sent the same number of retries "
          "but")
    verb = "cut" if peaks[True] < peaks[False] else "raised"  # see "Predict, then run"
    print(f"        {verb} that peak to {peaks[True]:,}.")


if __name__ == "__main__":
    main()
