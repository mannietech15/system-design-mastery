"""Merkle trees: one hash that summarises a whole dataset, and lets you find what changed.

Two replicas each hold 100,000 keys. Are they identical? Sending all 100,000 values to compare
is slow. A *Merkle tree* hashes the data in small groups (leaves), then hashes pairs of hashes,
and so on up to one *root* hash. Equal roots mean equal data. Different roots: compare the two
children, then only descend into the half that differs, and you find the changes by exchanging
a handful of hashes.

Reading order:
    1. leaf_hash, node_hash - the two hash rules (deliberately different; see below).
    2. MerkleTree           - root, find differences with another tree, and inclusion proofs.
    3. verify               - check a proof using only the root, the leaf and a few hashes.

Terms used below:
    inclusion proof - the sibling hashes along the path from one leaf to the root. With them,
                      anyone holding just the root can check that the leaf is in the tree.
    domain separation - leaves and inner nodes are hashed with different prefixes (0x00, 0x01),
                      so an inner node can never be passed off as a leaf.
This follows the tree shape and hashing of RFC 6962 (Certificate Transparency).
"""

from __future__ import annotations

import hashlib


def leaf_hash(data: bytes) -> bytes:
    return hashlib.sha256(b"\x00" + data).digest()


def node_hash(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(b"\x01" + left + right).digest()


def _split(count: int) -> int:
    """The largest power of two smaller than count: where RFC 6962 splits a range."""
    split = 1
    while split * 2 < count:
        split *= 2
    return split


class MerkleTree:
    def __init__(self, leaves: list[bytes]) -> None:
        if not leaves:
            raise ValueError("a Merkle tree needs at least one leaf")
        # Keep cached hashes consistent if the caller later edits their input list.
        self.leaves = list(leaves)
        self._cache: dict[tuple[int, int], bytes] = {}
        self.comparisons = 0  # hash comparisons made by the last diff()

    def _hash(self, start: int, end: int) -> bytes:
        """Hash of leaves[start:end], memoised so each range is computed once."""
        if (start, end) not in self._cache:
            if end - start == 1:
                value = leaf_hash(self.leaves[start])
            else:
                middle = start + _split(end - start)
                value = node_hash(self._hash(start, middle), self._hash(middle, end))
            self._cache[(start, end)] = value
        return self._cache[(start, end)]

    @property
    def root(self) -> bytes:
        return self._hash(0, len(self.leaves))

    def diff(self, other: MerkleTree) -> list[int]:
        """Indexes of leaves that differ, found by descending only into unequal subtrees."""
        if len(self.leaves) != len(other.leaves):
            raise ValueError("both trees must cover the same leaf ranges")
        self.comparisons = 0
        found: list[int] = []

        def walk(start: int, end: int) -> None:
            self.comparisons += 1
            if self._hash(start, end) == other._hash(start, end):
                return  # identical below here: skip the whole subtree
            if end - start == 1:
                found.append(start)
                return
            middle = start + _split(end - start)
            walk(start, middle)
            walk(middle, end)

        walk(0, len(self.leaves))
        return found

    def proof(self, index: int) -> list[bytes]:
        """Sibling hashes from leaf `index` up to the root, bottom first."""
        if not 0 <= index < len(self.leaves):
            raise IndexError(f"leaf {index} out of range")
        path: list[bytes] = []

        def collect(start: int, end: int) -> None:
            if end - start == 1:
                return
            middle = start + _split(end - start)
            if index < middle:
                collect(start, middle)
                path.append(self._hash(middle, end))
            else:
                collect(middle, end)
                path.append(self._hash(start, middle))

        collect(0, len(self.leaves))
        return path


def verify(leaf: bytes, index: int, leaf_count: int, path: list[bytes], root: bytes) -> bool:
    """Recompute the root from one leaf and its proof. Needs no other data."""
    if not 0 <= index < leaf_count:
        return False  # past the end, the walk would quietly check the last leaf instead

    def climb(start: int, end: int, remaining: list[bytes]) -> bytes:
        if end - start == 1:
            if remaining:
                # Extra hashes would be ignored, so a padded proof would still pass. A proof
                # must be exactly the path for this index in a tree of this size.
                raise ValueError("proof too long for this tree")
            return leaf_hash(leaf)
        middle = start + _split(end - start)
        sibling, rest = remaining[-1], remaining[:-1]  # the top-most sibling is last
        if index < middle:
            return node_hash(climb(start, middle, rest), sibling)
        return node_hash(sibling, climb(middle, end, rest))

    try:
        return climb(0, leaf_count, path) == root
    except (IndexError, ValueError):
        return False  # proof too short (IndexError) or too long (ValueError) for this tree


def root_without_domain_separation(leaves: list[bytes]) -> bytes:
    """THE BUG, kept for the demo: hash leaves and inner nodes the same way (plain SHA-256).

    Then an inner node, which is just the bytes left_hash + right_hash, is indistinguishable
    from a leaf whose data happens to be those 64 bytes. Two different datasets get one root.
    """
    def plain(start: int, end: int) -> bytes:
        if end - start == 1:
            return hashlib.sha256(leaves[start]).digest()
        middle = start + _split(end - start)
        return hashlib.sha256(plain(start, middle) + plain(middle, end)).digest()

    return plain(0, len(leaves))
