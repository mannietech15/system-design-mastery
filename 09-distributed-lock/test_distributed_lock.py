"""Tests for distributed_lock.py. Time is a FakeClock moved by hand."""

from __future__ import annotations

import unittest

from distributed_lock import FencedStorage, LockService


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class LockServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.locks = LockService(self.clock)

    def test_only_one_holder_at_a_time(self) -> None:
        self.assertIsNotNone(self.locks.acquire("x", "A", 10))
        self.assertIsNone(self.locks.acquire("x", "B", 10))
        self.assertEqual(self.locks.holder("x"), "A")

    def test_different_names_are_independent(self) -> None:
        self.assertIsNotNone(self.locks.acquire("x", "A", 10))
        self.assertIsNotNone(self.locks.acquire("y", "B", 10))

    def test_a_lease_expires_after_its_ttl(self) -> None:
        self.locks.acquire("x", "A", 10)
        self.clock.now = 9.99
        self.assertIsNone(self.locks.acquire("x", "B", 10))
        self.clock.now = 10
        self.assertIsNotNone(self.locks.acquire("x", "B", 10))

    def test_tokens_always_increase_even_across_expiry(self) -> None:
        first = self.locks.acquire("x", "A", 1)
        self.clock.now = 5
        second = self.locks.acquire("x", "B", 1)
        third = self.locks.acquire("y", "C", 1)
        self.assertLess(first.token, second.token)
        self.assertLess(second.token, third.token)

    def test_renew_extends_only_a_lease_you_still_hold(self) -> None:
        lease = self.locks.acquire("x", "A", 10)
        self.clock.now = 8
        renewed = self.locks.renew(lease, 10)
        self.assertEqual(renewed.expires_at, 18)
        self.clock.now = 30  # expired, and B takes it
        self.locks.acquire("x", "B", 10)
        self.assertIsNone(self.locks.renew(renewed, 10))

    def test_renew_rejects_nonpositive_ttl_without_changing_the_lease(self) -> None:
        for ttl in (0, -5, -0.5, float("nan")):
            with self.subTest(ttl=ttl):
                clock = FakeClock()
                locks = LockService(clock)
                lease = locks.acquire("x", "A", 10)
                with self.assertRaises(ValueError) as error:
                    locks.renew(lease, ttl)
                self.assertEqual(str(error.exception), f"ttl must be > 0, got {ttl}")
                # A rejected renewal must leave the original expiry and owner intact.
                clock.now = 9.99
                self.assertEqual(locks.holder("x"), "A")
                self.assertIsNone(locks.acquire("x", "B", 10))
                clock.now = 10
                self.assertIsNone(locks.holder("x"))

    def test_renew_accepts_a_positive_fractional_ttl(self) -> None:
        lease = self.locks.acquire("x", "A", 10)
        self.clock.now = 8
        renewed = self.locks.renew(lease, 0.5)
        self.assertEqual((renewed.name, renewed.owner, renewed.token),
                         (lease.name, lease.owner, lease.token))
        self.assertEqual(renewed.expires_at, 8.5)
        self.clock.now = 8.49
        self.assertEqual(self.locks.holder("x"), "A")
        self.clock.now = 8.5
        self.assertIsNone(self.locks.holder("x"))

    def test_safe_release_cannot_free_someone_elses_lock(self) -> None:
        stale = self.locks.acquire("x", "A", 10)
        self.clock.now = 11
        self.locks.acquire("x", "B", 10)
        self.assertFalse(self.locks.release(stale))
        self.assertEqual(self.locks.holder("x"), "B")

    def test_release_frees_your_own_lock(self) -> None:
        lease = self.locks.acquire("x", "A", 10)
        self.assertTrue(self.locks.release(lease))
        self.assertIsNotNone(self.locks.acquire("x", "B", 10))

    def test_unchecked_release_shows_the_bug(self) -> None:
        self.locks.acquire("x", "A", 10)
        self.clock.now = 11
        self.locks.acquire("x", "B", 10)
        self.locks.release_unchecked("x")  # A's late "DEL" removes B's lock
        self.assertIsNone(self.locks.holder("x"))

    def test_ttl_must_be_positive(self) -> None:
        # NaN passes `ttl <= 0` (every comparison with NaN is False), which would grant a
        # lease that never expires, so the check is written as `not ttl > 0`.
        for ttl in (0, -1, float("nan")):
            with self.subTest(ttl=ttl):
                with self.assertRaises(ValueError):
                    self.locks.acquire("x", "A", ttl)


    def test_infinite_ttl_is_refused(self) -> None:
        # Regression for #141: an infinite lease never expires.
        locks = LockService(FakeClock())
        for bad in (float("inf"), float("nan")):
            with self.subTest(ttl=bad):
                with self.assertRaises(ValueError):
                    locks.acquire("x", "A", bad)
        lease = locks.acquire("x", "A", 10.0)
        with self.assertRaises(ValueError):
            locks.renew(lease, float("inf"))


class FencedStorageTest(unittest.TestCase):
    def test_older_tokens_are_rejected_after_a_newer_write(self) -> None:
        storage = FencedStorage()
        self.assertTrue(storage.write("f", "new", token=34))
        self.assertFalse(storage.write("f", "old", token=33))
        self.assertEqual(storage.data["f"], "new")

    def test_equal_or_newer_tokens_are_accepted(self) -> None:
        storage = FencedStorage()
        storage.write("f", "a", token=5)
        self.assertTrue(storage.write("f", "b", token=5))
        self.assertTrue(storage.write("f", "c", token=6))

    def test_nan_token_is_refused(self) -> None:
        storage = FencedStorage()
        storage.write("f", "new", token=34)
        with self.assertRaises(ValueError):
            storage.write("f", "stale", token=float("nan"))
        self.assertEqual(storage.data["f"], "new")


    def test_without_checks_the_stale_write_wins(self) -> None:
        storage = FencedStorage(check_tokens=False)
        storage.write("f", "new", token=34)
        storage.write("f", "old", token=33)
        self.assertEqual(storage.data["f"], "old")


if __name__ == "__main__":
    unittest.main()
