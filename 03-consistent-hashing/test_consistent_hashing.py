"""Tests for consistent_hashing.py."""

from __future__ import annotations

import unittest
from collections import Counter

from consistent_hashing import HashRing, modulo_node, stable_hash

KEYS = [f"key-{n}" for n in range(5000)]


def ring_with(nodes: list[str], vnodes: int = 100) -> HashRing:
    ring = HashRing(vnodes_per_node=vnodes)
    for node in nodes:
        ring.add_node(node)
    return ring


class StableHashTest(unittest.TestCase):
    def test_is_the_same_every_call(self) -> None:
        # A fixed value, so a change of hash function (which would remap all data) fails loudly.
        self.assertEqual(stable_hash("user:42"), stable_hash("user:42"))
        self.assertEqual(stable_hash(""), 0xD41D8CD98F00B204E9800998ECF8427E)  # MD5 of ""


class HashRingTest(unittest.TestCase):
    def test_the_same_key_always_maps_to_the_same_node(self) -> None:
        ring = ring_with(["a", "b", "c"])
        self.assertEqual([ring.node_for("k") for _ in range(10)], [ring.node_for("k")] * 10)

    def test_adding_a_node_moves_about_one_nth_of_keys_and_only_to_the_new_node(self) -> None:
        ring = ring_with(["a", "b", "c", "d"])
        before = {key: ring.node_for(key) for key in KEYS}
        ring.add_node("e")
        moved = [key for key in KEYS if ring.node_for(key) != before[key]]
        self.assertTrue(all(ring.node_for(key) == "e" for key in moved))
        self.assertAlmostEqual(len(moved) / len(KEYS), 1 / 5, delta=0.06)

    def test_naive_modulo_moves_most_keys_for_comparison(self) -> None:
        moved = sum(modulo_node(k, ["a", "b", "c", "d"]) != modulo_node(k, list("abcde"))
                    for k in KEYS)
        self.assertGreater(moved / len(KEYS), 0.7)

    def test_removing_a_node_moves_only_that_nodes_keys(self) -> None:
        ring = ring_with(["a", "b", "c", "d"])
        before = {key: ring.node_for(key) for key in KEYS}
        ring.remove_node("b")
        for key in KEYS:
            if before[key] != "b":
                self.assertEqual(ring.node_for(key), before[key])
            else:
                self.assertNotEqual(ring.node_for(key), "b")

    def test_more_virtual_nodes_spread_keys_more_evenly(self) -> None:
        def worst_ratio(vnodes: int) -> float:
            ring = ring_with(list("abcde"), vnodes)  # build once, not once per key
            counts = Counter(ring.node_for(key) for key in KEYS)
            return max(counts.values()) / (len(KEYS) / 5)

        self.assertLess(worst_ratio(200), worst_ratio(1))
        self.assertLess(worst_ratio(200), 1.25)

    def test_weight_gives_a_node_a_proportionally_bigger_share(self) -> None:
        ring = HashRing(vnodes_per_node=100)
        ring.add_node("small")
        ring.add_node("big", weight=3)
        counts = Counter(ring.node_for(key) for key in KEYS)
        self.assertAlmostEqual(counts["big"] / len(KEYS), 0.75, delta=0.08)

    def test_replicas_are_distinct_nodes_starting_with_the_owner(self) -> None:
        ring = ring_with(["a", "b", "c", "d"])
        for key in KEYS[:500]:
            replicas = ring.nodes_for(key, 3)
            self.assertEqual(len(set(replicas)), 3)
            self.assertEqual(replicas[0], ring.node_for(key))

    def test_rejects_a_nonpositive_replica_count(self) -> None:
        ring = ring_with(["a", "b"])
        for count in (0, -1):
            with self.subTest(count=count), self.assertRaises(ValueError):
                ring.nodes_for("k", count)

    def test_a_single_node_owns_everything(self) -> None:
        ring = ring_with(["only"], vnodes=1)
        self.assertEqual({ring.node_for(key) for key in KEYS[:100]}, {"only"})

    def test_errors_are_clear(self) -> None:
        with self.assertRaises(LookupError):
            HashRing().node_for("k")
        ring = ring_with(["a", "b"])
        with self.assertRaises(ValueError):
            ring.add_node("a")
        with self.assertRaises(KeyError):
            ring.remove_node("zzz")
        with self.assertRaises(ValueError):
            ring.nodes_for("k", 3)
        with self.assertRaises(ValueError):
            HashRing(vnodes_per_node=0)
        with self.assertRaises(ValueError):
            ring.add_node("c", weight=0)

    def test_a_failed_add_leaves_the_ring_unchanged(self) -> None:
        ring = ring_with(["a"], vnodes=10)
        owners_before = [ring.node_for(key) for key in KEYS[:200]]
        for bad_weight in (1.5, True, "2"):
            with self.subTest(weight=bad_weight):
                with self.assertRaises(ValueError):
                    ring.add_node("b", bad_weight)
                self.assertEqual(ring.nodes, ["a"])
                self.assertEqual([ring.node_for(key) for key in KEYS[:200]], owners_before)
        ring.add_node("b")  # the name is still free
        self.assertEqual(set(ring.nodes_for("k", 2)), {"a", "b"})

    def test_vnodes_per_node_must_be_a_whole_number(self) -> None:
        # 2.5 used to be accepted, then the first add_node failed halfway and left a ghost node.
        for bad in (2.5, True, False, "3", 0, -1):
            with self.subTest(vnodes_per_node=bad):
                with self.assertRaises(ValueError) as caught:
                    HashRing(vnodes_per_node=bad)
                self.assertIn(repr(bad), str(caught.exception))

    def test_nodes_for_raises_instead_of_hanging_on_a_broken_ring(self) -> None:
        # Bypass add_node to fake the old bug's state: a node listed with no points.
        ring = ring_with(["a"], vnodes=10)
        ring._weights["ghost"] = 1
        with self.assertRaises(RuntimeError):
            ring.nodes_for("k", 2)


if __name__ == "__main__":
    unittest.main()
