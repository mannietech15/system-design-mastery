"""Tests for sharding.py."""

from __future__ import annotations

import unittest

from sharding import HashPartitioner, RangePartitioner, ShardedTable


def range_partitioner_boundaries(table: ShardedTable) -> list[str]:
    return table.partitioner.boundaries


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

    def test_mutating_the_callers_list_does_not_move_shards(self) -> None:
        # Regression for #143: boundaries was aliased, so appending to it broke inserts.
        bounds = ["b", "m"]
        table = ShardedTable(RangePartitioner(bounds), "k")
        bounds.append("z")
        table.insert("1", {"k": "zz"})  # IndexError before the copy
        self.assertEqual(range_partitioner_boundaries(table), ["b", "m"])

    def test_an_inverted_range_touches_no_shard(self) -> None:
        self.assertEqual(self.ranges.shards_for_range("z", "a"), [])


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

    def test_non_integer_shard_count_is_refused(self) -> None:
        for bad in (2.5, True, float("nan")):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    HashPartitioner(bad)

    def test_an_inverted_range_touches_no_shard(self) -> None:
        self.assertEqual(HashPartitioner(4).shards_for_range("z", "a"), [])


    def test_bad_shard_count_raises(self) -> None:
        with self.assertRaises(ValueError):
            HashPartitioner(0)


class ShardedTableTest(unittest.TestCase):
    def test_reusing_the_input_row_does_not_change_its_shard_key(self) -> None:
        table = ShardedTable(RangePartitioner(["m"]), shard_key="user")
        row = {"user": "alice", "plan": "free"}
        table.insert("1", row)
        row["user"] = "zed"

        original, _ = table.find_by_shard_key("alice")
        changed, _ = table.find_by_shard_key("zed")
        self.assertEqual(original, [{"user": "alice", "plan": "free"}])
        self.assertEqual(changed, [])

    def edit_a_result(self, query: str, *args: str) -> ShardedTable:
        """Inserts one row, runs `query`, and edits the shard key of the row it returned."""
        table = ShardedTable(HashPartitioner(4), "user")
        table.insert("order-1", {"user": "ada"})
        rows, _ = getattr(table, query)(*args)
        rows[0]["user"] = "bob"
        return table

    def assert_unchanged(self, table: ShardedTable) -> None:
        self.assertEqual(table.find_by_shard_key("ada"), ([{"user": "ada"}], 1))
        self.assertEqual(table.find_by_shard_key("bob"), ([], 1))
        self.assertEqual(table.find_by_other_column("user", "bob"), ([], 4))

    def test_editing_a_shard_key_lookup_result_does_not_change_the_table(self) -> None:
        self.assert_unchanged(self.edit_a_result("find_by_shard_key", "ada"))

    def test_editing_a_range_query_result_does_not_change_the_table(self) -> None:
        self.assert_unchanged(self.edit_a_result("find_shard_key_range", "a", "b"))

    def test_editing_an_other_column_result_does_not_change_the_table(self) -> None:
        self.assert_unchanged(self.edit_a_result("find_by_other_column", "user", "ada"))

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
