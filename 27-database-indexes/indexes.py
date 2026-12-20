"""Two ways to index a table, a B-tree and an LSM tree, with every disk page they touch counted.

An *index* is a sorted copy of one column that says where each row lives, so the database can look
a value up instead of reading the whole table. Disks read and write whole *pages*, not single
rows, so an index costs as many disk trips as the pages it touches. This file counts them.

Reading order:
    1. BufferPool - the pages kept in memory. Any other page costs a disk read.
    2. BTree      - sorted pages, updated in place. PostgreSQL's default index.
    3. LSMTree    - sorted files, merged but never edited. Used by RocksDB and Cassandra.

Terms used below:
    dirty     - changed in memory, but not yet written back to disk.
    leaf      - a page on the B-tree's bottom level. Only leaves hold values.
    memtable  - the LSM tree's newest writes, still in memory.
    run       - one sorted file on disk (RocksDB and Cassandra call it an SSTable).

SIMPLIFICATION: pages are Python objects and the "disk" is two counters. Real databases also log
every write first, so a crash loses nothing (chapter 11). Both trees pay that cost equally.
Give one index keys of one type only, such as all int or all str, so that they can be sorted.
"""

from __future__ import annotations

import sys
from bisect import bisect_left, bisect_right
from collections.abc import Hashable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Reuse chapter 02's cache and chapter 08's filter by importing them, not copying them.
for chapter in ("02-lru-cache", "08-bloom-filter"):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / chapter))
from bloom_filter import BloomFilter, optimal_size  # noqa: E402  (after the path change)
from lru_cache import LRUCache  # noqa: E402


def _check_whole(name: str, value: int, minimum: int) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise ValueError(f"{name} must be a whole number >= {minimum}, got {value!r}")


class BufferPool:
    """Keeps the most recently used pages in memory and counts the trips to disk."""

    def __init__(self, pages: int) -> None:
        self._cached: LRUCache[Hashable, bool] = LRUCache(pages)  # page -> is it dirty?
        self.reads = self.writes = 0

    def read(self, page: Hashable) -> None:
        if page in self._cached:
            self._cached.get(page)  # marks it recently used, and keeps it dirty if it was
        else:
            self.reads += 1
            self._keep(page, dirty=False)

    def write(self, page: Hashable) -> None:
        # Only memory changes now. The disk write waits until the page is evicted, so a page
        # changed 50 times while it stays cached is written once.
        self._keep(page, dirty=True)

    def _keep(self, page: Hashable, dirty: bool) -> None:
        evicted = self._cached.put(page, dirty)
        if evicted is not None and evicted[1]:
            self.writes += 1

    def flush(self) -> None:
        """Write every dirty page back, as a database does at a checkpoint."""
        for page in reversed(list(self._cached.keys())):  # oldest first preserves recency
            self.writes += bool(self._cached.get(page))
            self._cached.put(page, False)


@dataclass(eq=False)  # two pages are never "equal": the buffer pool tracks each one by identity
class _Page:
    """One B-tree page. A leaf has values and a link to the next leaf; others have children."""
    keys: list
    values: list
    children: list[_Page]
    next: _Page | None = None


class BTree:
    """A B+ tree: the kind databases use, where every value sits in a leaf."""

    def __init__(self, pool: BufferPool, page_size: int) -> None:
        _check_whole("page_size", page_size, 2)  # a page of 1 key can't be split in two
        self.pool = pool
        self.page_size = page_size  # most keys one page holds
        self.root = _Page([], [], [])
        self.height = self.pages = 1
        self._version = 0

    def put(self, key: Any, value: Any) -> None:
        split = self._insert(self.root, key, value)
        if split is not None:  # the root itself split: the only way a B-tree gets taller
            self.root = _Page([split[0]], [], [self.root, split[1]])
            self.height, self.pages = self.height + 1, self.pages + 1
            self.pool.write(self.root)
        self._version += 1

    def _insert(self, page: _Page, key: Any, value: Any) -> tuple[Any, _Page] | None:
        """Insert below `page`. If it had to split, return (first key on the right, new page)."""
        self.pool.read(page)
        if page.children:
            at = bisect_right(page.keys, key)
            split = self._insert(page.children[at], key, value)
            if split is None:
                return None  # the child had room, so this page doesn't change
            page.keys.insert(at, split[0])
            page.children.insert(at + 1, split[1])
        else:
            at = bisect_left(page.keys, key)
            if page.keys[at:at + 1] == [key]:
                page.values[at] = value
            else:
                page.keys.insert(at, key)
                page.values.insert(at, value)
        self.pool.write(page)
        return self._split(page) if len(page.keys) > self.page_size else None

    def _split(self, page: _Page) -> tuple[Any, _Page]:
        half = len(page.keys) // 2
        middle = page.keys[half]
        if page.children:  # `middle` moves up to the parent instead of staying in either half
            right = _Page(page.keys[half + 1:], [], page.children[half + 1:])
            del page.children[half + 1:]
        else:
            right = _Page(page.keys[half:], page.values[half:], [], page.next)
            del page.values[half:]
            page.next = right
        del page.keys[half:]
        self.pages += 1
        self.pool.write(right)
        return middle, right

    def _leaf_for(self, key: Any) -> _Page:
        page = self.root
        self.pool.read(page)
        while page.children:
            page = page.children[bisect_right(page.keys, key)]
            self.pool.read(page)
        return page

    def get(self, key: Any, default: Any = None) -> Any:
        leaf = self._leaf_for(key)
        at = bisect_left(leaf.keys, key)
        return leaf.values[at] if leaf.keys[at:at + 1] == [key] else default

    def range(self, low: Any, high: Any) -> Iterator[tuple[Any, Any]]:
        """Every (key, value) with low <= key < high, in order: find `low`, then walk right."""
        version = self._version
        leaf: _Page | None = self._leaf_for(low)
        at = bisect_left(leaf.keys, low)
        while leaf is not None:
            for key, value in zip(leaf.keys[at:], leaf.values[at:]):
                if key >= high:
                    return
                yield key, value
                # PostgreSQL keeps scans consistent with snapshots (MVCC):
                # https://www.postgresql.org/docs/current/mvcc-intro.html
                if self._version != version:
                    raise RuntimeError("B-tree changed during range scan")
            leaf, at = leaf.next, 0
            if leaf is not None:
                self.pool.read(leaf)


def _filter_key(key: Any) -> str:
    """The text a Bloom filter stores for a key. Equal keys must give the same text, or the
    filter says "definitely not here" about a key that is: 5, 5.0 and True are one dict key."""
    if isinstance(key, bool) or (isinstance(key, float) and key.is_integer()):
        key = int(key)
    return repr(key)


class _Run:
    """One sorted file. Never edited, so it's written once, front to back, in full pages."""

    def __init__(self, entries: list[tuple[Any, Any]], false_positive_rate: float | None) -> None:
        self.keys = [key for key, _ in entries]
        self.values = [value for _, value in entries]
        self.bloom: BloomFilter | None = None
        if false_positive_rate is not None:
            self.bloom = BloomFilter.for_capacity(len(entries), false_positive_rate)
            for key in self.keys:
                self.bloom.add(_filter_key(key))


class LSMTree:
    """A log-structured merge tree: collect writes in memory, write them out sorted, merge later."""

    def __init__(self, pool: BufferPool, page_size: int, memtable_size: int, fanout: int = 4,
                 false_positive_rate: float | None = 0.01) -> None:
        _check_whole("page_size", page_size, 1)
        _check_whole("memtable_size", memtable_size, 1)
        _check_whole("fanout", fanout, 2)  # merging 1 run would rewrite it forever
        if false_positive_rate is not None:
            optimal_size(1, false_positive_rate)  # raises now, not at the first flush
        self.pool, self.page_size, self.memtable_size = pool, page_size, memtable_size
        self.fanout = fanout  # this many runs on one level are merged into one on the next
        self.false_positive_rate = false_positive_rate  # None: no Bloom filters
        self.memtable: dict[Any, Any] = {}
        self.levels: list[list[_Run]] = []  # levels[0] is the newest; in a level, the last is

    def put(self, key: Any, value: Any) -> None:
        self.memtable[key] = value  # no disk page is touched, whatever the key is
        if len(self.memtable) >= self.memtable_size:
            self.flush()

    def flush(self) -> None:
        """Write the memtable out as a new run, then merge any level that is now full."""
        entries, self.memtable, level = self.memtable, {}, 0
        while entries:
            if level == len(self.levels):
                self.levels.append([])
            run = _Run(sorted(entries.items()), self.false_positive_rate)
            self.levels[level].append(run)
            self.pool.writes += self._pages(run)
            entries = {}
            if len(self.levels[level]) == self.fanout:
                for old in self.levels[level]:  # oldest first, so newer values overwrite older
                    self.pool.reads += self._pages(old)
                    entries.update(zip(old.keys, old.values))
                self.levels[level] = []
                level += 1

    def _pages(self, run: _Run) -> int:
        return -(-len(run.keys) // self.page_size)  # rounded up: the last page may be part full

    def get(self, key: Any, default: Any = None) -> Any:
        if key in self.memtable:
            return self.memtable[key]
        for level in self.levels:
            for run in reversed(level):  # newest first, so the first match is the current value
                if run.bloom is not None and _filter_key(key) not in run.bloom:
                    continue  # "definitely not here": skip this file without touching the disk
                at = bisect_left(run.keys, key)
                # SIMPLIFICATION: each file's first-key-per-page list is in memory, so finding
                # the right page is free. Reading that page is not, even if the key isn't there.
                self.pool.read((run, min(at, len(run.keys) - 1) // self.page_size))
                if run.keys[at:at + 1] == [key]:
                    return run.values[at]
        return default

    @property
    def runs(self) -> int:
        return sum(len(level) for level in self.levels)
