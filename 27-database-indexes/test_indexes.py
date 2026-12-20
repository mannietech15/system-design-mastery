"""Tests for the B-tree, the LSM tree and the page counting. Run with: python -m unittest"""

from __future__ import annotations

import random
import unittest

from indexes import BTree, BufferPool, LSMTree


def shuffled(count: int, seed: int = 1) -> list[int]:
    return random.Random(seed).sample(range(count), count)


def btree(keys=(), page_size: int = 4, pool: int = 8) -> BTree:
    tree = BTree(BufferPool(pool), page_size)
    for key in keys:
        tree.put(key, f"row {key}")
    return tree


def lsm(keys=(), memtable_size: int = 10, fanout: int = 3, rate: float | None = 0.01) -> LSMTree:
    tree = LSMTree(BufferPool(8), 4, memtable_size, fanout, rate)
    for key in keys:
        tree.put(key, f"row {key}")
    return tree


class BufferPoolTest(unittest.TestCase):
    def test_a_page_in_memory_is_read_from_disk_once(self) -> None:
        pool = BufferPool(2)
        for page in ("a", "a", "b", "a"):
            pool.read(page)
        self.assertEqual(pool.reads, 2)

    def test_a_page_changed_many_times_is_written_once_when_evicted(self) -> None:
        pool = BufferPool(1)
        for _ in range(50):
            pool.write("a")
        self.assertEqual(pool.writes, 0)
        pool.read("b")
        self.assertEqual(pool.writes, 1)

    def test_reading_a_dirty_page_does_not_lose_its_write(self) -> None:
        pool = BufferPool(1)
        pool.write("a")
        pool.read("a")
        pool.read("b")
        self.assertEqual(pool.writes, 1)

    def test_flush_writes_each_dirty_page_once(self) -> None:
        pool = BufferPool(4)
        pool.write("a")
        pool.write("b")
        pool.read("c")
        pool.flush()
        pool.flush()  # nothing is dirty any more
        self.assertEqual(pool.writes, 2)

    def test_flush_preserves_eviction_order(self) -> None:
        pool = BufferPool(3)
        pool.write("old")
        pool.read("middle")
        pool.write("recent")
        pool.flush()
        self.assertEqual(pool.writes, 2)

        pool.read("new")
        before = pool.reads
        pool.read("recent")
        self.assertEqual(pool.reads, before)
        pool.read("middle")
        self.assertEqual(pool.reads, before)
        pool.read("old")
        self.assertEqual(pool.reads, before + 1)
        pool.flush()
        self.assertEqual(pool.writes, 2)


class BTreeTest(unittest.TestCase):
    def check_shape(self, tree: BTree) -> None:
        """Keys sorted, no page overfull, every leaf at the same depth, every page counted."""
        depths, pages = set(), 0

        def walk(page, depth: int) -> None:
            nonlocal pages
            pages += 1
            self.assertEqual(page.keys, sorted(set(page.keys)))
            self.assertLessEqual(len(page.keys), tree.page_size)
            if page.children:
                self.assertEqual(len(page.children), len(page.keys) + 1)
                for child in page.children:
                    walk(child, depth + 1)
            else:
                self.assertEqual(len(page.values), len(page.keys))
                depths.add(depth)

        walk(tree.root, 1)
        self.assertEqual(depths, {tree.height})
        self.assertEqual(pages, tree.pages)

    def test_every_insert_order_gives_a_balanced_tree_with_every_key(self) -> None:
        for page_size in (2, 3, 4, 9):
            for keys in (range(300), range(299, -1, -1), shuffled(300)):
                with self.subTest(page_size=page_size, first=keys[0]):
                    tree = btree(keys, page_size)
                    self.check_shape(tree)
                    self.assertEqual([tree.get(key) for key in range(300)],
                                     [f"row {key}" for key in range(300)])

    def test_missing_keys_return_the_default(self) -> None:
        self.assertIsNone(btree().get(1))
        self.assertEqual(btree(range(0, 100, 2)).get(51, "none"), "none")

    def test_putting_a_key_again_replaces_its_value(self) -> None:
        tree = btree(shuffled(100))
        pages = tree.pages
        for key in range(100):
            tree.put(key, "new")
        self.assertEqual([value for _, value in tree.range(0, 100)], ["new"] * 100)
        self.assertEqual(tree.pages, pages)

    def test_a_range_is_sorted_and_stops_before_high(self) -> None:
        tree = btree(shuffled(200))
        for low, high in ((0, 200), (50, 60), (-5, 3), (195, 999), (60, 50), (7, 7)):
            with self.subTest(low=low, high=high):
                self.assertEqual([key for key, _ in tree.range(low, high)],
                                 list(range(max(low, 0), min(high, 200))))
        self.assertEqual(list(btree().range(0, 10)), [])

    def test_range_refuses_writes_between_yields(self) -> None:
        for key in (-0.5, 0):
            with self.subTest(key=key):
                tree = btree(range(20), page_size=4)
                rows = tree.range(0, 1)
                self.assertEqual(next(rows), (0, "row 0"))
                tree.put(key, "new")
                with self.assertRaisesRegex(RuntimeError, "changed during range scan"):
                    next(rows)

    def test_a_lookup_reads_one_page_per_level(self) -> None:
        tree = btree(shuffled(1000), page_size=10)
        tree.pool = BufferPool(50)
        tree.get(500)
        self.assertEqual(tree.pool.reads, tree.height)
        self.assertLess(tree.height, 5)

    def test_random_keys_write_far_more_pages_than_increasing_keys(self) -> None:
        writes = []
        for keys in (shuffled(3000), range(3000)):
            tree = btree(keys, page_size=20, pool=10)
            tree.pool.flush()
            writes.append(tree.pool.writes)
        self.assertGreater(writes[0], 5 * writes[1])


class LSMTreeTest(unittest.TestCase):
    def test_every_key_is_found_whatever_level_it_is_on(self) -> None:
        tree = lsm(shuffled(500))
        self.assertGreater(len(tree.levels), 2)
        self.assertEqual([tree.get(key) for key in range(500)],
                         [f"row {key}" for key in range(500)])
        self.assertEqual(tree.get(500, "none"), "none")

    def test_int_and_float_spellings_of_a_key_find_each_other(self) -> None:
        for seed in range(5):
            rng = random.Random(seed)
            model, tree = {}, lsm(memtable_size=rng.randint(1, 8))
            for step in range(200):
                number = rng.randrange(40)
                key = rng.choice((number, float(number), number == 1 or number))
                tree.put(key, step)
                model[key] = step
            for number in range(45):
                for probe in (number, float(number)):
                    self.assertEqual(tree.get(probe, "none"), model.get(probe, "none"), probe)
        self.assertEqual(tree.get(1.5, "none"), "none")  # a real fraction is a different key

    def test_it_always_agrees_with_a_dict_and_a_btree(self) -> None:
        for seed in range(10):
            rng = random.Random(seed)
            model, tree, sorted_tree = {}, lsm(memtable_size=rng.randint(1, 12)), btree()
            for step in range(300):
                key = rng.randrange(60)  # few keys, so most writes replace an older value
                for store in (tree, sorted_tree):
                    store.put(key, step)
                model[key] = step
                probe = rng.randrange(60)
                with self.subTest(seed=seed, step=step):
                    self.assertEqual(tree.get(probe), model.get(probe))
                    self.assertEqual(sorted_tree.get(probe), model.get(probe))

    def test_a_put_touches_no_disk_until_the_memtable_is_full(self) -> None:
        tree = lsm(range(9), memtable_size=10)
        self.assertEqual((tree.pool.reads, tree.pool.writes), (0, 0))
        tree.put(9, "row 9")
        self.assertEqual((tree.pool.reads, tree.pool.writes), (0, 3))  # 10 keys, 4 to a page

    def test_full_levels_are_merged_into_one_file(self) -> None:
        tree = lsm(range(90), memtable_size=10, fanout=3)
        self.assertEqual([len(level) for level in tree.levels], [0, 0, 1])
        self.assertEqual(tree.runs, 1)

    def test_flushing_an_empty_memtable_writes_nothing(self) -> None:
        tree = lsm(range(10))
        tree.flush()
        self.assertEqual((tree.runs, tree.pool.writes), (1, 3))

    def test_bloom_filters_save_reads_without_changing_answers(self) -> None:
        even = [key * 2 for key in shuffled(400)]
        plain, filtered = lsm(even, rate=None), lsm(even, rate=0.01)
        reads = []
        for tree in (plain, filtered):
            before = tree.pool.reads
            self.assertEqual([tree.get(key) for key in range(1, 800, 2)], [None] * 400)
            reads.append(tree.pool.reads - before)
        self.assertLess(reads[1] * 5, reads[0])

    def test_random_and_increasing_keys_cost_the_same(self) -> None:
        self.assertEqual(lsm(shuffled(500)).pool.writes, lsm(range(500)).pool.writes)


class ValidationTest(unittest.TestCase):
    def test_sizes_must_be_whole_numbers(self) -> None:
        for bad in (0, -1, 2.5, True, float("nan"), float("inf"), "4"):
            for build in (lambda: BufferPool(bad), lambda: BTree(BufferPool(1), bad),
                          lambda: LSMTree(BufferPool(1), bad, 10),
                          lambda: LSMTree(BufferPool(1), 4, bad),
                          lambda: LSMTree(BufferPool(1), 4, 10, fanout=bad)):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    build()

    def test_a_size_that_could_never_split_or_merge_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            BTree(BufferPool(1), 1)
        with self.assertRaises(ValueError):
            LSMTree(BufferPool(1), 4, 10, fanout=1)

    def test_a_bad_bloom_rate_is_rejected_before_any_write(self) -> None:
        for rate in (0, 1, -0.5, float("nan")):
            with self.subTest(rate=rate), self.assertRaises(ValueError):
                lsm(rate=rate)


if __name__ == "__main__":
    unittest.main()
