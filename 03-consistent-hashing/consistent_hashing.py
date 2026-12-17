"""Consistent hashing with virtual nodes, plus the naive `hash % N` it replaces.

When data is spread over several servers (each slice is a *shard*), every client needs the same
answer to "which server holds key K?". The obvious rule, `hash(K) % number_of_servers`, gives
the right answer until you add or remove a server. Then N changes, and almost every key's answer
changes with it, so almost all your data has to move.

A *hash ring* fixes that. Picture the hash output as a circle. Each server is placed at points
on it, and a key belongs to the first server point found walking clockwise from the key's own
position. Adding a server only takes over the arcs just before its points. Everything else stays.

Reading order:
    1. stable_hash   - a hash that gives the same number in every process, on every machine.
    2. modulo_node   - the naive baseline, for comparison.
    3. HashRing      - the ring, its virtual nodes, and replica placement.

Terms used below:
    virtual node - one of many points a single server occupies on the ring. More points per
                   server means each one owns many small arcs instead of one big one, so the
                   load evens out.
    weight       - lets a bigger server own proportionally more points.
"""

from __future__ import annotations

import bisect
import hashlib


def stable_hash(text: str) -> int:
    # Not Python's built-in hash(): for strings it is salted with a random value per process
    # (see PYTHONHASHSEED), so two servers would disagree about where a key lives.
    # MD5 is fine here: we need an even spread, not security.
    return int.from_bytes(hashlib.md5(text.encode("utf-8")).digest(), "big")


def modulo_node(key: str, nodes: list[str]) -> str:
    """The naive rule: hash the key, take it modulo the number of nodes."""
    if not nodes:
        raise LookupError("no nodes")
    return nodes[stable_hash(key) % len(nodes)]


class HashRing:
    """Maps keys to nodes so that adding or removing a node moves as few keys as possible."""

    def __init__(self, vnodes_per_node: int = 100) -> None:
        # Check the type here, not later: a float like 2.5 would only fail inside add_node's
        # range(), after the node was recorded, leaving a ghost node that owns no points.
        # bool is a subclass of int, so True would otherwise pass as 1.
        if (
            not isinstance(vnodes_per_node, int)
            or isinstance(vnodes_per_node, bool)
            or vnodes_per_node < 1
        ):
            raise ValueError(
                f"vnodes_per_node must be a whole number >= 1, got {vnodes_per_node!r}"
            )
        self.vnodes_per_node = vnodes_per_node
        # Two parallel lists kept sorted by position: _positions[i] is owned by _owners[i].
        # Sorted, so "first point clockwise from here" is a binary search: O(log n).
        self._positions: list[int] = []
        self._owners: list[str] = []
        self._weights: dict[str, int] = {}

    @property
    def nodes(self) -> list[str]:
        return sorted(self._weights)

    def add_node(self, node: str, weight: int = 1) -> None:
        # Check everything before changing anything: a failed call must leave the ring as it was.
        # A half-added node (listed in _weights, with no points) would make nodes_for walk forever.
        if node in self._weights:
            raise ValueError(f"node {node!r} is already on the ring")
        if not isinstance(weight, int) or isinstance(weight, bool) or weight < 1:
            raise ValueError(f"weight must be a whole number >= 1, got {weight!r}")
        self._weights[node] = weight
        for i in range(self.vnodes_per_node * weight):
            # Each virtual node is just a different label hashed to a different spot.
            position = stable_hash(f"{node}#vnode{i}")
            index = bisect.bisect(self._positions, position)
            self._positions.insert(index, position)
            self._owners.insert(index, node)

    def remove_node(self, node: str) -> None:
        if node not in self._weights:
            raise KeyError(f"node {node!r} is not on the ring")
        del self._weights[node]
        kept = [(p, o) for p, o in zip(self._positions, self._owners) if o != node]
        self._positions = [p for p, _ in kept]
        self._owners = [o for _, o in kept]

    def _first_index(self, key: str) -> int:
        if not self._positions:
            raise LookupError("the ring is empty")
        # bisect_right finds the first point strictly after the key. Past the last point we
        # wrap around to index 0: that's what makes it a ring rather than a line.
        return bisect.bisect_right(self._positions, stable_hash(key)) % len(self._positions)

    def node_for(self, key: str) -> str:
        """The node that owns `key`."""
        return self._owners[self._first_index(key)]

    def nodes_for(self, key: str, count: int) -> list[str]:
        """`count` distinct nodes to hold copies of `key`, in order. The first is node_for(key).

        Keep walking clockwise, skipping points owned by a node already chosen. Without the skip,
        two neighbouring virtual nodes of the same server could both "hold a copy", and losing
        that one machine would lose every copy.
        """
        if count < 1:
            raise ValueError("replica count must be at least 1")
        if count > len(self._weights):
            raise ValueError(f"asked for {count} nodes but the ring has {len(self._weights)}")
        chosen: list[str] = []
        start = self._first_index(key)
        # At most one lap: every point is visited once, so a broken invariant raises, not hangs.
        for step in range(len(self._positions)):
            owner = self._owners[(start + step) % len(self._positions)]
            if owner not in chosen:
                chosen.append(owner)
                if len(chosen) == count:
                    return chosen
        raise RuntimeError(f"only {len(chosen)} of {count} nodes own points on the ring")
