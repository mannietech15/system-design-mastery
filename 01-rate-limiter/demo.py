"""Demo: one noisy client vs. a limit of 10 requests per second.

SIMULATION: no real server or network. Requests are generated in memory, and time is a simulated
clock that we move forward ourselves. The demo runs instantly and prints the same output on
every run.
"""

from __future__ import annotations

import random

from rate_limiter import SlidingWindowCounter, TokenBucket

LIMIT_PER_SECOND = 10
DURATION_SECONDS = 5.0
SLICE_SECONDS = 0.5  # width of each row in the printed timeline


class SimulatedClock:
    """A clock we control. Both limiters read it instead of the real time."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def generate_traffic() -> list[float]:
    """100 request timestamps: 30 fired at the same instant, then 70 scattered at random."""
    rng = random.Random(42)  # fixed seed, so the output matches the README exactly
    burst = [0.0] * 30  # e.g. a client retrying 30 failed calls at once
    rest = [round(rng.uniform(0.5, DURATION_SECONDS), 3) for _ in range(70)]
    return sorted(burst + rest)


def main() -> None:
    clock = SimulatedClock()
    bucket = TokenBucket(capacity=LIMIT_PER_SECOND, refill_rate=LIMIT_PER_SECOND, clock=clock)
    window = SlidingWindowCounter(limit=LIMIT_PER_SECOND, window_seconds=1.0, clock=clock)
    requests = generate_traffic()

    print(f"SIMULATION: 1 client, 100 requests in {DURATION_SECONDS:g} s, "
          f"limit = {LIMIT_PER_SECOND} requests/second")
    print("[1/3] Traffic: a burst of 30 requests at t=0, then 70 spread over "
          f"0.5-{DURATION_SECONDS:.1f} s.")
    print("[2/3] Sending every request through both limiters (same timestamps for both)...")
    print()

    slices = int(DURATION_SECONDS / SLICE_SECONDS)
    sent = [0] * slices
    bucket_ok = [0] * slices
    window_ok = [0] * slices
    first_retry_after: float | None = None

    for timestamp in requests:
        clock.now = timestamp
        row = min(int(timestamp / SLICE_SECONDS), slices - 1)
        sent[row] += 1
        if bucket.allow():
            bucket_ok[row] += 1
        elif first_retry_after is None:
            # What a real server would put in the Retry-After header of its 429 response.
            first_retry_after = bucket.retry_after()
        if window.allow():
            window_ok[row] += 1

    print(f"{'time (s)':<12}{'sent':>6}{'token bucket':>16}{'sliding window':>18}")
    print("-" * 52)
    for row in range(slices):
        start = row * SLICE_SECONDS
        label = f"{start:.1f}-{start + SLICE_SECONDS:.1f}"
        print(f"{label:<12}{sent[row]:>6}{bucket_ok[row]:>16}{window_ok[row]:>18}")
    print("-" * 52)
    print(f"{'total':<12}{sum(sent):>6}{sum(bucket_ok):>16}{sum(window_ok):>18}")
    print()

    steady = LIMIT_PER_SECOND * DURATION_SECONDS
    print("[3/3] What the numbers mean:")
    print(f"  Ceiling over {DURATION_SECONDS:g} s: token bucket {steady + LIMIT_PER_SECOND:.0f} "
          f"(starts full: {LIMIT_PER_SECOND} burst + {steady:.0f}), sliding window ~{steady:.0f}")
    if first_retry_after is None:
        print("  The token bucket rejected nothing, so no Retry-After was needed")
    else:
        print(f"  First rejected request was told: Retry-After {first_retry_after:.2f} s")
    print()
    print(f"RESULT: the burst of {sent[0]} was cut to {bucket_ok[0]} (bucket) and "
          f"{window_ok[0]} (window).")
    print(f"        Right after it, the bucket allowed {bucket_ok[1]} more in 0.5-1.0 s; "
          f"the window allowed {window_ok[1]}.")
    print("        A token bucket forgives a burst quickly; a sliding window remembers it.")


if __name__ == "__main__":
    main()
