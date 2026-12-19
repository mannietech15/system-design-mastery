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
        nan, inf = float("nan"), float("inf")
        for args in ((-1, 0.1, 1.0), (2.5, 1.0, 10.0), (True, 1.0, 10.0), (False, 1.0, 10.0),
                     (3, 0, 1.0), (3, nan, 1.0), (3, inf, inf), (3, True, 2.0),
                     (3, 1.0, 0.5), (3, 1.0, nan), (1100, 1.0, inf), (3, 1.0, True)):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    backoff_delays(*args, jitter=False, rng=random.Random(1))  # type: ignore

    def test_zero_attempts_and_large_finite_cap_work(self) -> None:
        self.assertEqual(backoff_delays(0, 1.0, 10.0, False, random.Random(1)), [])
        delays = backoff_delays(1100, 1.0, 1e300, False, random.Random(1))
        self.assertEqual(len(delays), 1100)
        self.assertEqual(delays[-1], 1e300)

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

    def test_editing_params_after_a_request_does_not_alter_the_stored_request(self) -> None:
        store = IdempotencyStore(60, clock=lambda: 0.0)
        params = {"amount": 100}
        self.assertEqual(store.handle("k", params, lambda: "charged 100"), "charged 100")

        params["amount"] = 999
        with self.assertRaises(IdempotencyConflict):
            store.handle("k", params, lambda: "charged 999")

        self.assertEqual(store.handle("k", {"amount": 100}, lambda: "x"), "charged 100")

    def test_editing_the_first_response_does_not_alter_the_replay(self) -> None:
        store = IdempotencyStore(60, clock=lambda: 0.0)
        first = store.handle("k", {"amount": 50}, lambda: {"charge": "ch_1", "amount": 50})
        first["amount"] = 0

        replay = store.handle("k", {"amount": 50}, lambda: {"charge": "ch_2", "amount": 50})
        self.assertEqual(replay, {"charge": "ch_1", "amount": 50})

    def test_editing_a_replayed_response_does_not_alter_the_next_replay(self) -> None:
        store = IdempotencyStore(60, clock=lambda: 0.0)
        response = {"charge": "ch_1", "items": [{"sku": "a", "qty": 1}]}
        store.handle("k", {}, lambda: response)

        replay = store.handle("k", {}, lambda: {})
        replay["charge"] = "edited"
        replay["items"][0]["qty"] = 99  # nested: a shallow copy would still share this dict

        self.assertEqual(store.handle("k", {}, lambda: {}),
                         {"charge": "ch_1", "items": [{"sku": "a", "qty": 1}]})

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

    def test_cleanup_work_does_not_grow_with_the_number_of_stored_keys(self) -> None:
        checks = []
        for stored in (100, 1_000):
            store = IdempotencyStore(ttl_seconds=100, clock=self.clock)
            for number in range(stored):
                store.handle(f"k{number}", {}, self.charge)
            before = store.expiry_checks
            store.handle("new", {}, self.charge)  # nothing has expired yet
            checks.append(store.expiry_checks - before)
        self.assertEqual(checks, [1, 1])

    def test_cleanup_only_looks_at_keys_that_expired_plus_one(self) -> None:
        for number in range(50):
            self.clock.now = number
            self.store.handle(f"k{number}", {}, self.charge)
        self.clock.now = 109  # keys started at 0..9 are at least 100 s old
        before = self.store.expiry_checks
        self.store.handle("new", {}, self.charge)
        self.assertEqual(self.store.expiry_checks - before, 10 + 1)
        self.assertEqual(len(self.store), 40 + 1)

    def test_a_key_still_being_processed_is_kept_and_does_not_block_cleanup(self) -> None:
        self.store.handle("done", {}, self.charge)  # started at 0, finished
        seen = {}

        def slow() -> str:
            self.clock.now = 500  # far past the TTL while this key is unfinished
            self.store.handle("other", {}, self.charge)
            seen["done_forgotten"] = "done" not in self.store._entries
            with self.assertRaises(IdempotencyConflict):
                self.store.handle("slow", {}, self.charge)  # still claimed
            return "ok"

        self.clock.now = 1
        self.store.handle("slow", {}, slow)
        self.assertTrue(seen["done_forgotten"])
        self.assertTrue(self.store._entries["slow"].done)  # kept, then finished normally

    def test_a_slow_request_expires_by_its_start_time_not_its_finish_time(self) -> None:
        def slow() -> str:
            self.clock.now = 10
            self.store.handle("fast", {}, self.charge)  # starts and finishes at 10
            return "slow-result"

        self.store.handle("slow", {}, slow)  # started at 0, finished after "fast"
        self.clock.now = 100  # "slow" is 100 s old, "fast" only 90
        self.store.handle("probe", {}, self.charge)
        self.assertEqual(sorted(self.store._entries), ["fast", "probe"])
        self.clock.now = 110
        self.store.handle("probe", {}, self.charge)
        self.assertEqual(sorted(self.store._entries), ["probe"])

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
        for bad_ttl in (0, -1, float("nan"), float("inf"), float("-inf"), True, False):
            with self.subTest(ttl_seconds=bad_ttl):
                with self.assertRaises(ValueError):
                    IdempotencyStore(ttl_seconds=bad_ttl)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
