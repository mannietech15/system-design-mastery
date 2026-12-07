"""Tests for merkle_tree.py."""

from __future__ import annotations

import hashlib
import unittest

from merkle_tree import MerkleTree, leaf_hash, node_hash, root_without_domain_separation, verify


def data(count: int) -> list[bytes]:
    return [f"item-{n}".encode() for n in range(count)]


class RootTest(unittest.TestCase):
    def test_single_leaf_root_follows_rfc_6962(self) -> None:
        self.assertEqual(MerkleTree([b"x"]).root, hashlib.sha256(b"\x00x").digest())

    def test_two_leaves_hash_as_a_node(self) -> None:
        self.assertEqual(MerkleTree([b"a", b"b"]).root,
                         node_hash(leaf_hash(b"a"), leaf_hash(b"b")))

    def test_any_change_or_reorder_changes_the_root(self) -> None:
        base = data(10)
        root = MerkleTree(base).root
        self.assertNotEqual(MerkleTree(base[:9] + [b"item-X"]).root, root)
        self.assertNotEqual(MerkleTree(base[1:] + base[:1]).root, root)

    def test_empty_tree_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            MerkleTree([])

    def test_tree_is_independent_of_the_callers_list(self) -> None:
        original = data(4)
        expected_leaves = list(original)
        tree = MerkleTree(original)
        expected_root = tree.root

        original[2] = b"changed"

        self.assertEqual(tree.leaves, expected_leaves)
        self.assertEqual(tree.root, expected_root)
        self.assertEqual(tree.diff(MerkleTree(expected_leaves)), [])


class DiffTest(unittest.TestCase):
    def test_finds_exactly_the_changed_leaves(self) -> None:
        a = data(1000)
        b = list(a)
        for index in (3, 500, 999):
            b[index] = b"changed"
        self.assertEqual(MerkleTree(a).diff(MerkleTree(b)), [3, 500, 999])

    def test_identical_trees_need_one_comparison(self) -> None:
        tree = MerkleTree(data(1000))
        self.assertEqual(tree.diff(MerkleTree(data(1000))), [])
        self.assertEqual(tree.comparisons, 1)

    def test_one_difference_costs_about_two_comparisons_per_level(self) -> None:
        a, b = data(1024), data(1024)
        b[700] = b"changed"
        tree = MerkleTree(a)
        tree.diff(MerkleTree(b))
        self.assertLessEqual(tree.comparisons, 2 * 10 + 1)

    def test_trees_of_different_sizes_cannot_be_compared(self) -> None:
        with self.assertRaises(ValueError):
            MerkleTree(data(4)).diff(MerkleTree(data(5)))


class ProofTest(unittest.TestCase):
    def test_every_leaf_verifies_for_many_tree_sizes(self) -> None:
        for count in (1, 2, 3, 5, 7, 8, 13, 100):
            tree = MerkleTree(data(count))
            for index in range(count):
                self.assertTrue(verify(data(count)[index], index, count, tree.proof(index),
                                       tree.root), (count, index))

    def test_a_tampered_leaf_or_wrong_index_fails(self) -> None:
        tree = MerkleTree(data(16))
        proof = tree.proof(5)
        self.assertFalse(verify(b"item-5!", 5, 16, proof, tree.root))
        self.assertFalse(verify(b"item-5", 6, 16, proof, tree.root))

    def test_an_index_past_the_end_fails(self) -> None:
        # Regression for issue #5: the walk used to fall through to the last leaf.
        tree = MerkleTree(data(5))
        for index in (5, 99, -1):
            self.assertFalse(verify(data(5)[4], index, 5, tree.proof(4), tree.root), index)

    def test_a_padded_or_shortened_proof_fails(self) -> None:
        tree = MerkleTree(data(5))
        proof = tree.proof(4)
        self.assertFalse(verify(data(5)[4], 4, 5, [b"junk"] + proof, tree.root))
        self.assertFalse(verify(data(5)[4], 4, 5, proof[1:], tree.root))

    def test_proof_length_is_logarithmic(self) -> None:
        self.assertEqual(len(MerkleTree(data(1024)).proof(0)), 10)

    def test_out_of_range_index_raises(self) -> None:
        with self.assertRaises(IndexError):
            MerkleTree(data(4)).proof(4)


class DomainSeparationTest(unittest.TestCase):
    def test_plain_hashing_lets_a_forged_leaf_match_a_real_tree(self) -> None:
        honest = [b"a", b"b"]
        forged = [hashlib.sha256(b"a").digest() + hashlib.sha256(b"b").digest()]
        self.assertEqual(root_without_domain_separation(honest),
                         root_without_domain_separation(forged))
        self.assertNotEqual(MerkleTree(honest).root, MerkleTree(forged).root)


if __name__ == "__main__":
    unittest.main()
