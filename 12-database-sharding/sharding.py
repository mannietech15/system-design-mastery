"""Database sharding: split one table across several databases by range or by hash.

When a table outgrows one machine (too much data, too many writes), you split its rows across
several databases, called *shards*. Every row goes to exactly one shard, chosen from one of its
columns: the *shard key*. How you map key -> shard decides which queries stay cheap.

Reading order:
    1. RangePartitioner  - shard by key ranges: [..., "b"), ["b", "m"), ["m", ...). Keeps
                           neighbours together, so range queries touch few shards.
    2. HashPartitioner   - shard by hash(key) % N. Spreads keys evenly, but neighbours end up
                           on different shards, so range queries must ask every shard.
    3. ShardedTable      - stores rows in the shards and counts which shards each operation
                           touches, which is the cost that matters.

Terms used below:
    hot shard       - one shard receiving far more work than the others.
    scatter-gather  - sending a query to every shard and merging the answers.
"""

from __future__ import annotations

import bisect
import sys
from pathlib import Path
from typing import Protocol

# Reuse chapter 03's stable hash by importing it, not copying it.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "03-consistent-hashing"))
from consistent_hashing import stable_hash  # noqa: E402


class Partitioner(Protocol):
    shard_count: int

    def shard_for(self, key: str) -> int: ...

    def shards_for_range(self, low: str, high: str) -> list[int]: ...


class RangePartitioner:
    """Shard i holds keys in [boundaries[i-1], boundaries[i]). Boundaries must be sorted."""

    def __init__(self, boundaries: list[str]) -> None:
        if boundaries != sorted(set(boundaries)):
            raise ValueError("boundaries must be sorted and unique")
        self.boundaries = list(boundaries)  # a copy: the caller editing theirs must not move ours
        self.shard_count = len(boundaries) + 1

    def shard_for(self, key: str) -> int:
        return bisect.bisect_right(self.boundaries, key)

    def shards_for_range(self, low: str, high: str) -> list[int]:
        if low > high:  # no key satisfies low <= key <= high, so no shard needs to be asked
            return []
        # Neighbouring keys live together, so a range maps to a short run of shards.
        return list(range(self.shard_for(low), self.shard_for(high) + 1))


class HashPartitioner:
    def __init__(self, shard_count: int) -> None:
        # bool is an int subclass, but True as "1 shard" is almost surely a mistake.
        if not isinstance(shard_count, int) or isinstance(shard_count, bool) or shard_count < 1:
            raise ValueError(f"shard_count must be an int >= 1, got {shard_count!r}")
        self.shard_count = shard_count

    def shard_for(self, key: str) -> int:
        return stable_hash(key) % self.shard_count

    def shards_for_range(self, low: str, high: str) -> list[int]:
        if low > high:  # same rule as RangePartitioner: an empty range asks no shard
            return []
        # Hashing scatters neighbours, so any key in the range could be anywhere: ask everyone.
        return list(range(self.shard_count))


class ShardedTable:
    def __init__(self, partitioner: Partitioner, shard_key: str) -> None:
        self.partitioner = partitioner
        self.shard_key = shard_key  # which column of a row decides its shard
        self.shards: list[dict[str, dict[str, str]]] = [{} for _ in range(partitioner.shard_count)]
        self.writes_per_shard = [0] * partitioner.shard_count
        self._primary_keys: set[str] = set()  # across ALL shards, to enforce uniqueness

    def insert(self, primary_key: str, row: dict[str, str]) -> int:
        """Store a NEW row on the shard its shard-key column maps to. Like SQL INSERT, a
        primary key that already exists is an error."""
        if self.shard_key not in row:
            raise KeyError(f"row has no shard key column {self.shard_key!r}")
        if primary_key in self._primary_keys:
            # Each shard only sees its own keys, so no single shard can catch this. Silently
            # storing it would leave two copies if the shard key changed (old shard, new shard).
            raise ValueError(f"primary key {primary_key!r} already exists")
        shard = self.partitioner.shard_for(row[self.shard_key])
        # Reusing the input dict must not change the shard key without moving the row.
        self.shards[shard][primary_key] = dict(row)
        self._primary_keys.add(primary_key)
        self.writes_per_shard[shard] += 1
        return shard

    def find_by_shard_key(self, value: str) -> tuple[list[dict[str, str]], int]:
        """Rows whose shard key equals `value`, and how many shards were asked (always 1)."""
        shard = self.shards[self.partitioner.shard_for(value)]
        # Copies, like insert(): editing a result must not change a stored row's shard key.
        return [dict(row) for row in shard.values() if row[self.shard_key] == value], 1

    def find_shard_key_range(self, low: str, high: str) -> tuple[list[dict[str, str]], int]:
        """Rows with low <= shard key <= high, and how many shards were asked."""
        asked = self.partitioner.shards_for_range(low, high)
        rows = [dict(row) for index in asked for row in self.shards[index].values()
                if low <= row[self.shard_key] <= high]
        return rows, len(asked)

    def find_by_other_column(self, column: str, value: str) -> tuple[list[dict[str, str]], int]:
        """Any other column: the partitioner can't help, so every shard is asked."""
        rows = [dict(row) for shard in self.shards for row in shard.values()
                if row.get(column) == value]
        return rows, len(self.shards)
