"""Tests for rate_limiter.py. Time is a FakeClock we move by hand, so nothing ever sleeps."""

from __future__ import annotations

import unittest

from rate_limiter import SlidingWindowCounter, TokenBucket


class FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def count_allowed(limiter: TokenBucket | SlidingWindowCounter, attempts: int) -> int:
    return sum(limiter.allow() for _ in range(attempts))


class TokenBucketTest(unittest.TestCase):
    def test_a_full_bucket_allows_a_burst_up_to_capacity_then_rejects(self) -> None:
        bucket = TokenBucket(capacity=5, refill_rate=1, clock=FakeClock())
        self.assertEqual(count_allowed(bucket, 8), 5)

    def test_tokens_come_back_at_the_refill_rate(self) -> None:
        clock = FakeClock()
        bucket = TokenBucket(capacity=5, refill_rate=2, clock=clock)
        count_allowed(bucket, 5)  # empty it
        clock.advance(1.0)  # 1 s x 2 tokens/s = 2 tokens
        self.assertEqual(count_allowed(bucket, 5), 2)

    def test_a_long_idle_period_never_saves_up_more_than_capacity(self) -> None:
        clock = FakeClock()
        bucket = TokenBucket(capacity=3, refill_rate=10, clock=clock)
        clock.advance(3600)
        self.assertEqual(count_allowed(bucket, 10), 3)

    def test_capacity_one_allows_one_request_per_refill(self) -> None:
        clock = FakeClock()
        bucket = TokenBucket(capacity=1, refill_rate=1, clock=clock)
        self.assertTrue(bucket.allow())
        self.assertFalse(bucket.allow())
        clock.advance(1.0)
        self.assertTrue(bucket.allow())

    def test_retry_after_is_zero_with_tokens_and_exact_when_empty(self) -> None:
        bucket = TokenBucket(capacity=1, refill_rate=4, clock=FakeClock())
        self.assertEqual(bucket.retry_after(), 0.0)
        bucket.allow()
        self.assertAlmostEqual(bucket.retry_after(), 0.25)  # 1 token / 4 per second

    def test_long_run_allowed_count_is_capacity_plus_rate_times_time(self) -> None:
        # The property this algorithm guarantees: allowed <= capacity + rate x elapsed.
        clock = FakeClock()
        bucket = TokenBucket(capacity=10, refill_rate=10, clock=clock)
        allowed = 0
        for _ in range(1000):  # 100 requests/s for 10 s, ten times the limit
            allowed += bucket.allow()
            clock.advance(0.01)
        self.assertLessEqual(allowed, 10 + 10 * 10)
        self.assertGreaterEqual(allowed, 10 * 10)

    def test_invalid_config_raises_value_error(self) -> None:
        for capacity, rate in [(0, 1), (-1, 1), (1, 0), (1, -2)]:
            with self.subTest(capacity=capacity, rate=rate):
                with self.assertRaises(ValueError):
                    TokenBucket(capacity=capacity, refill_rate=rate, clock=FakeClock())


class SlidingWindowCounterTest(unittest.TestCase):
    def test_allows_up_to_the_limit_inside_one_window(self) -> None:
        window = SlidingWindowCounter(limit=5, window_seconds=1, clock=FakeClock())
        self.assertEqual(count_allowed(window, 8), 5)

    def test_the_previous_window_counts_in_proportion_to_its_overlap(self) -> None:
        clock = FakeClock()
        window = SlidingWindowCounter(limit=10, window_seconds=1, clock=clock)
        count_allowed(window, 10)  # fill window 0
        clock.advance(1.5)  # halfway into window 1: half of window 0 still overlaps
        self.assertAlmostEqual(window.estimated_count(), 5.0)
        self.assertEqual(count_allowed(window, 10), 5)

    def test_a_burst_at_a_window_boundary_does_not_double_the_limit(self) -> None:
        # A naive fixed window would allow 10 at t=0.99 and 10 more at t=1.01.
        clock = FakeClock(0.99)
        window = SlidingWindowCounter(limit=10, window_seconds=1, clock=clock)
        first = count_allowed(window, 10)
        clock.advance(0.02)
        second = count_allowed(window, 10)
        self.assertEqual(first, 10)
        self.assertEqual(second, 0)

    def test_a_silent_window_resets_the_previous_count(self) -> None:
        clock = FakeClock()
        window = SlidingWindowCounter(limit=4, window_seconds=1, clock=clock)
        count_allowed(window, 4)
        clock.advance(2.0)  # window 1 was empty, so window 0 no longer matters
        self.assertEqual(window.estimated_count(), 0.0)
        self.assertEqual(count_allowed(window, 4), 4)

    def test_no_fixed_window_ever_allows_more_than_the_limit(self) -> None:
        # The estimate is always >= the current window's real count, so this always holds.
        clock = FakeClock()
        window = SlidingWindowCounter(limit=10, window_seconds=1, clock=clock)
        allowed_per_window = [0] * 10
        for _ in range(1000):  # 100 requests/s for 10 s
            if window.allow():
                # Bucket by the clock itself, so float rounding can't misplace a request.
                allowed_per_window[int(clock.now // 1)] += 1
            clock.advance(0.01)
        self.assertTrue(all(count <= 10 for count in allowed_per_window), allowed_per_window)

    def test_limit_one_and_small_windows_work(self) -> None:
        clock = FakeClock()
        window = SlidingWindowCounter(limit=1, window_seconds=0.1, clock=clock)
        self.assertTrue(window.allow())
        self.assertFalse(window.allow())
        clock.advance(0.2)  # two windows later: fully reset
        self.assertTrue(window.allow())

    def test_invalid_config_raises_value_error(self) -> None:
        for limit, seconds in [(0, 1), (-3, 1), (1, 0), (1, -1)]:
            with self.subTest(limit=limit, seconds=seconds):
                with self.assertRaises(ValueError):
                    SlidingWindowCounter(limit=limit, window_seconds=seconds, clock=FakeClock())


if __name__ == "__main__":
    unittest.main()
