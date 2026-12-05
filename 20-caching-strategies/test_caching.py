"""Tests for caching.py."""

from __future__ import annotations

import random
import unittest

from caching import CacheAside, Database, WriteBack, WriteThrough, simulate_hot_key


def db_with(**data: str) -> Database:
    database = Database()
    database.data = dict(data)
    return database


class CacheAsideTest(unittest.TestCase):
    def test_a_miss_loads_from_the_database_once(self) -> None:
        cache = CacheAside(db_with(a="1"))
        self.assertEqual([cache.get("a"), cache.get("a")], ["1", "1"])
        self.assertEqual((cache.db.reads, cache.hits, cache.misses), (1, 1, 1))

    def test_a_write_deletes_the_cached_copy(self) -> None:
        cache = CacheAside(db_with(a="1"))
        cache.get("a")
        cache.set("a", "2")
        self.assertNotIn("a", cache.cache)
        self.assertEqual(cache.get("a"), "2")  # reloaded, never stale

    def test_missing_keys_are_not_cached(self) -> None:
        cache = CacheAside(db_with())
        self.assertIsNone(cache.get("nope"))
        self.assertNotIn("nope", cache.cache)

    def test_hit_rate_starts_at_zero(self) -> None:
        self.assertEqual(CacheAside(db_with()).hit_rate, 0.0)


class WriteThroughTest(unittest.TestCase):
    def test_a_write_updates_both(self) -> None:
        cache = WriteThrough(db_with())
        cache.set("a", "1")
        self.assertEqual((cache.db.data["a"], cache.cache["a"]), ("1", "1"))
        self.assertEqual(cache.get("a"), "1")
        self.assertEqual(cache.db.reads, 0)


class WriteBackTest(unittest.TestCase):
    def test_writes_reach_the_database_only_on_flush(self) -> None:
        cache = WriteBack(db_with())
        cache.set("a", "1")
        self.assertNotIn("a", cache.db.data)
        self.assertEqual(cache.flush(), 1)
        self.assertEqual(cache.db.data["a"], "1")

    def test_repeated_writes_to_one_key_cost_one_database_write(self) -> None:
        cache = WriteBack(db_with())
        for n in range(10):
            cache.set("a", str(n))
        cache.flush()
        self.assertEqual((cache.db.writes, cache.db.data["a"]), (1, "9"))

    def test_a_crash_loses_unflushed_writes(self) -> None:
        cache = WriteBack(db_with())
        cache.set("a", "1")
        cache.flush()
        cache.set("b", "2")
        cache.set("c", "3")
        self.assertEqual(cache.crash(), 2)
        self.assertEqual(cache.db.data, {"a": "1"})


class StampedeTest(unittest.TestCase):
    def arrivals(self, seed: int = 1) -> list[float]:
        rng, now, out = random.Random(seed), 0.0, []
        while now < 20:
            now += rng.expovariate(200)
            out.append(now)
        return out

    def test_naive_stampede_is_about_rate_times_recompute_time(self) -> None:
        result = simulate_hot_key(self.arrivals(), 10.0, 0.2, "naive", random.Random(1))
        self.assertAlmostEqual(result.db_loads, 40, delta=15)

    def test_single_flight_loads_once_but_others_wait(self) -> None:
        result = simulate_hot_key(self.arrivals(), 10.0, 0.2, "single-flight", random.Random(1))
        self.assertEqual(result.db_loads, 1)
        self.assertGreater(result.waited, 10)

    def test_xfetch_refreshes_before_expiry_so_almost_nobody_waits(self) -> None:
        for seed in range(20):
            result = simulate_hot_key(self.arrivals(seed), 10.0, 0.2, "xfetch",
                                      random.Random(seed))
            self.assertLessEqual(result.waited, 3)
            self.assertGreater(result.early_by, 0)

    def test_xfetch_survives_a_random_draw_of_exactly_zero(self) -> None:
        # Regression for issue #21: random() can return 0.0, and log(0.0) is undefined.
        class ZeroRng(random.Random):
            def random(self) -> float:
                return 0.0

        result = simulate_hot_key([1.0, 2.0], 10.0, 1.0, "xfetch", ZeroRng())
        self.assertEqual(result.db_loads, 0)  # a zero draw gives no head start

    def test_nothing_happens_before_expiry_without_xfetch(self) -> None:
        result = simulate_hot_key([1.0, 2.0, 3.0], 10.0, 0.2, "naive", random.Random(1))
        self.assertEqual((result.db_loads, result.waited), (0, 0))

    def test_nonpositive_recompute_raises(self) -> None:
        for recompute in (0.0, -1.0):
            with self.subTest(recompute=recompute), self.assertRaises(ValueError):
                simulate_hot_key([], 10.0, recompute, "xfetch", random.Random(1))

    def test_nonpositive_beta_raises(self) -> None:
        for beta in (0.0, -1.0):
            with self.subTest(beta=beta), self.assertRaises(ValueError):
                simulate_hot_key([], 10.0, 1.0, "xfetch", random.Random(1), beta=beta)

    def test_unknown_mode_raises(self) -> None:
        with self.assertRaises(ValueError):
            simulate_hot_key([], 1.0, 0.1, "magic", random.Random(1))


if __name__ == "__main__":
    unittest.main()
