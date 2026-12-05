"""Tests for sharding.py."""

from __future__ import annotations

import unittest

from sharding import HashPartitioner, RangePartitioner, ShardedTable


def key(n: int) -> str:
    return f"k{n:05d}"


class RangePartitionerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ranges = RangePartitioner(["b", "m"])

    def test_keys_go_to_the_range_they_fall_in(self) -> None:
        self.assertEqual([self.ranges.shard_for(k) for k in ("a", "b", "c", "m", "z")],
                         [0, 1, 1, 2, 2])

    def test_a_range_query_touches_only_overlapping_shards(self) -> None:
        self.assertEqual(self.ranges.shards_for_range("c", "d"), [1])
        self.assertEqual(self.ranges.shards_for_range("a", "n"), [0, 1, 2])

    def test_increasing_keys_all_land_on_the_last_shard(self) -> None:
        ranges = RangePartitioner([key(100), key(200)])
        self.assertEqual({ranges.shard_for(key(n)) for n in range(300, 400)}, {2})

    def test_boundaries_must_be_sorted_and_unique(self) -> None:
        for bad in (["m", "b"], ["b", "b"]):
            with self.assertRaises(ValueError):
                RangePartitioner(bad)


class HashPartitionerTest(unittest.TestCase):
    def test_increasing_keys_spread_evenly(self) -> None:
        hashed = HashPartitioner(4)
        counts = [0] * 4
        for n in range(4000):
            counts[hashed.shard_for(key(n))] += 1
        self.assertTrue(all(800 < count < 1200 for count in counts), counts)

    def test_every_range_query_asks_every_shard(self) -> None:
        self.assertEqual(HashPartitioner(4).shards_for_range("a", "b"), [0, 1, 2, 3])

    def test_bad_shard_count_raises(self) -> None:
        with self.assertRaises(ValueError):
            HashPartitioner(0)


class ShardedTableTest(unittest.TestCase):
    def build(self, partitioner: object, shard_key: str) -> ShardedTable:
        table = ShardedTable(partitioner, shard_key)
        for n in range(200):
            table.insert(key(n), {"id": key(n), "customer": f"c{n % 7}"})
        return table

    def test_every_row_is_stored_exactly_once(self) -> None:
        table = self.build(HashPartitioner(3), "id")
        self.assertEqual(sum(len(shard) for shard in table.shards), 200)

    def test_lookup_by_shard_key_asks_one_shard(self) -> None:
        table = self.build(HashPartitioner(3), "customer")
        rows, asked = table.find_by_shard_key("c3")
        self.assertEqual((len(rows), asked), (29, 1))

    def test_range_query_returns_the_same_rows_either_way(self) -> None:
        by_range = self.build(RangePartitioner([key(100)]), "id")
        by_hash = self.build(HashPartitioner(2), "id")
        rows_r, asked_r = by_range.find_shard_key_range(key(10), key(19))
        rows_h, asked_h = by_hash.find_shard_key_range(key(10), key(19))
        self.assertEqual(sorted(r["id"] for r in rows_r), sorted(r["id"] for r in rows_h))
        self.assertEqual((len(rows_r), asked_r, asked_h), (10, 1, 2))

    def test_other_columns_must_ask_every_shard(self) -> None:
        table = self.build(HashPartitioner(3), "id")
        rows, asked = table.find_by_other_column("customer", "c0")
        self.assertEqual((len(rows), asked), (29, 3))

    def test_a_row_without_the_shard_key_is_rejected(self) -> None:
        table = ShardedTable(HashPartitioner(2), "customer")
        with self.assertRaises(KeyError):
            table.insert("x", {"id": "x"})

    def test_a_duplicate_primary_key_is_rejected_even_on_another_shard(self) -> None:
        # Regression test: re-inserting with a changed shard key used to keep both copies.
        table = ShardedTable(RangePartitioner(["m"]), "city")
        table.insert("u1", {"city": "berlin", "name": "ann"})
        with self.assertRaises(ValueError):
            table.insert("u1", {"city": "paris", "name": "ann"})
        self.assertEqual(table.find_by_other_column("name", "ann"), ([{"city": "berlin",
                                                                       "name": "ann"}], 2))


if __name__ == "__main__":
    unittest.main()
