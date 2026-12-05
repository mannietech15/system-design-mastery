"""Tests for idempotency.py."""

from __future__ import annotations

import random
import unittest

from idempotency import IdempotencyConflict, IdempotencyStore, backoff_delays


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class BackoffTest(unittest.TestCase):
    def test_without_jitter_delays_double_until_the_cap(self) -> None:
        delays = backoff_delays(6, base=0.1, cap=1.0, jitter=False, rng=random.Random(1))
        self.assertEqual([round(d, 3) for d in delays], [0.1, 0.2, 0.4, 0.8, 1.0, 1.0])

    def test_with_jitter_delays_stay_between_zero_and_the_ceiling(self) -> None:
        rng = random.Random(1)
        for _ in range(200):
            for attempt, delay in enumerate(backoff_delays(5, 0.1, 1.0, True, rng)):
                self.assertGreaterEqual(delay, 0)
                self.assertLessEqual(delay, min(1.0, 0.1 * 2 ** attempt))

    def test_jitter_spreads_clients_that_failed_together(self) -> None:
        rng = random.Random(2)
        first_retries = {round(backoff_delays(1, 1.0, 1.0, True, rng)[0], 2) for _ in range(100)}
        self.assertGreater(len(first_retries), 50)

    def test_bad_arguments_raise(self) -> None:
        for args in ((-1, 0.1, 1.0), (3, 0, 1.0), (3, 1.0, 0.5)):
            with self.assertRaises(ValueError):
                backoff_delays(*args, jitter=False, rng=random.Random(1))

    def test_long_schedule_caps_without_overflow(self) -> None:
        jittered = backoff_delays(2000, 0.1, 10, True, random.Random(1))
        self.assertEqual(len(jittered), 2000)
        for delay in jittered:
            self.assertGreaterEqual(delay, 0)
            self.assertLessEqual(delay, 10)

        deterministic = backoff_delays(2000, 0.1, 10, False, random.Random(1))
        self.assertEqual(len(deterministic), 2000)
        self.assertTrue(all(delay <= 10 for delay in deterministic))
        self.assertEqual(deterministic[-1], 10)


class IdempotencyStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.store = IdempotencyStore(ttl_seconds=100, clock=self.clock)
        self.calls = 0

    def charge(self) -> str:
        self.calls += 1
        return f"receipt-{self.calls}"

    def test_the_operation_runs_once_per_key(self) -> None:
        first = self.store.handle("k", {"amount": 5}, self.charge)
        second = self.store.handle("k", {"amount": 5}, self.charge)
        self.assertEqual((first, second, self.calls, self.store.replays),
                         ("receipt-1", "receipt-1", 1, 1))

    def test_different_keys_run_separately(self) -> None:
        self.store.handle("a", {}, self.charge)
        self.store.handle("b", {}, self.charge)
        self.assertEqual(self.calls, 2)

    def test_reusing_a_key_with_different_params_is_rejected(self) -> None:
        self.store.handle("k", {"amount": 5}, self.charge)
        with self.assertRaises(IdempotencyConflict):
            self.store.handle("k", {"amount": 500}, self.charge)
        self.assertEqual(self.calls, 1)

    def test_a_concurrent_duplicate_sees_in_progress(self) -> None:
        def slow_charge() -> str:
            # While the first request is still running, its duplicate arrives.
            with self.assertRaises(IdempotencyConflict):
                self.store.handle("k", {}, self.charge)
            return "done"

        self.assertEqual(self.store.handle("k", {}, slow_charge), "done")
        self.assertEqual(self.calls, 0)

    def test_a_failed_operation_can_be_retried(self) -> None:
        def broken() -> str:
            raise ConnectionError("card network down")

        with self.assertRaises(ConnectionError):
            self.store.handle("k", {}, broken)
        self.assertEqual(self.store.handle("k", {}, self.charge), "receipt-1")

    def test_keys_expire_after_the_ttl(self) -> None:
        self.store.handle("k", {}, self.charge)
        self.clock.now = 99
        self.store.handle("k", {}, self.charge)
        self.assertEqual(self.calls, 1)
        self.clock.now = 100
        self.store.handle("k", {}, self.charge)  # forgotten: runs again
        self.assertEqual(self.calls, 2)

    def test_an_interrupted_operation_releases_its_key(self) -> None:
        # Regression test: only Exception released the key, so an interrupt (a BaseException)
        # left it "in progress" forever, and _expire_old never removes unfinished entries.
        store = IdempotencyStore(ttl_seconds=60, clock=lambda: 0.0)

        def interrupted() -> str:
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            store.handle("k1", {"amount": 5}, interrupted)
        self.assertEqual(store.handle("k1", {"amount": 5}, lambda: "charged"), "charged")

    def test_empty_key_and_bad_ttl_raise(self) -> None:
        with self.assertRaises(ValueError):
            self.store.handle("", {}, self.charge)
        with self.assertRaises(ValueError):
            IdempotencyStore(ttl_seconds=0)


if __name__ == "__main__":
    unittest.main()
