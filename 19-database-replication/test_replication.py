"""Tests for replication.py."""

from __future__ import annotations

import random
import unittest

from replication import ReplicatedDatabase, Replica


def db(mode: str, delays: tuple[tuple[float, float], ...] = ((10, 10), (100, 100))) -> \
        ReplicatedDatabase:
    replicas = [Replica(f"r{i}", d) for i, d in enumerate(delays)]
    return ReplicatedDatabase(replicas, mode, random.Random(1))


class WriteTest(unittest.TestCase):
    def test_lsns_count_up(self) -> None:
        database = db("async")
        self.assertEqual([database.write("k", str(n), n)[0] for n in range(3)], [1, 2, 3])

    def test_ack_time_depends_on_the_mode(self) -> None:
        for mode, expected in (("async", 0), ("semi-sync", 10), ("sync", 100)):
            with self.subTest(mode=mode):
                self.assertEqual(db(mode).write("k", "v", 0)[1], expected)

    def test_entries_arrive_in_log_order(self) -> None:
        database = db("async", ((1, 200),))
        for n in range(50):
            database.write("k", str(n), n)
        arrivals = database.replicas[0].arrivals
        self.assertEqual(arrivals, sorted(arrivals))

    def test_bad_configuration_raises(self) -> None:
        with self.assertRaises(ValueError):
            db("quorum")
        with self.assertRaises(ValueError):
            ReplicatedDatabase([], "async", random.Random(1))


class ReadTest(unittest.TestCase):
    def test_a_lagging_replica_returns_the_old_value(self) -> None:
        database = db("async")
        database.write("k", "old", 0)
        database.write("k", "new", 500)
        slow = database.replicas[1]
        self.assertEqual(database.read("k", slow, 550), ("old", "r1"))
        self.assertEqual(database.read("k", slow, 650), ("new", "r1"))

    def test_a_freshness_token_never_returns_stale_data(self) -> None:
        database = db("async")
        lsn, _ = database.write("k", "mine", 0)
        value, source = database.read("k", database.replicas[1], 5, min_lsn=lsn)
        self.assertEqual((value, source), ("mine", "primary"))

    def test_a_caught_up_replica_serves_the_token_itself(self) -> None:
        database = db("async")
        lsn, _ = database.write("k", "mine", 0)
        self.assertEqual(database.read("k", database.replicas[0], 20, min_lsn=lsn), ("mine", "r0"))

    def test_the_primary_does_not_return_a_write_that_has_not_happened_yet(self) -> None:
        database = db("async")
        lsn, _ = database.write("k", "old", 0)
        database.write("k", "new", 100)
        slow = database.replicas[1]
        self.assertEqual(database.read("k", slow, 5, min_lsn=lsn), ("old", "primary"))
        # A write is on the primary from the moment it's made.
        self.assertEqual(database.read("k", slow, 100, min_lsn=lsn + 1), ("new", "primary"))


class FailoverTest(unittest.TestCase):
    def run_writes(self, mode: str) -> ReplicatedDatabase:
        database = db(mode)
        for n in range(20):
            database.write("k", str(n), n * 10)
        return database

    def test_async_loses_acknowledged_writes(self) -> None:
        _, lost = self.run_writes("async").fail_over(195)
        self.assertGreater(len(lost), 0)

    def test_semi_sync_loses_nothing_if_the_acking_replica_survives(self) -> None:
        promoted, lost = self.run_writes("semi-sync").fail_over(195)
        self.assertEqual((promoted.name, lost), ("r0", []))

    def test_semi_sync_loses_writes_if_the_acking_replica_dies_too(self) -> None:
        database = self.run_writes("semi-sync")
        _, lost = database.fail_over(195, survivors=[database.replicas[1]])
        self.assertGreater(len(lost), 0)

    def test_sync_never_loses_acknowledged_writes(self) -> None:
        database = self.run_writes("sync")
        for survivors in (None, [database.replicas[0]], [database.replicas[1]]):
            self.assertEqual(database.fail_over(195, survivors=survivors)[1], [])

    def test_no_survivors_raises(self) -> None:
        with self.assertRaises(ValueError):
            self.run_writes("async").fail_over(100, survivors=[])


class ReplicaInputTest(unittest.TestCase):
    def test_delay_range_must_be_nonnegative_and_ordered(self) -> None:
        for pair in ((-50, -40), (50, 10), (float("nan"), 1), (0,), ("0", 1)):
            with self.subTest(pair=pair):
                with self.assertRaisesRegex(ValueError, "delay_ms"):
                    Replica("r", pair)
        self.assertEqual(Replica("r", (0, 0)).delay_ms, (0, 0))


if __name__ == "__main__":
    unittest.main()
