"""A small multi-version database with four isolation levels, and a way to test every timing.

A *transaction* is a group of reads and writes that takes effect completely or not at all. When
several run at once, their steps mix. An *isolation level* is the database's promise about how
much of that mixing a transaction can notice.

Reading order:
    1. Isolation    - the four levels, weakest first.
    2. Database     - keeps every committed version of every key.
    3. Transaction  - reads, buffered writes, and the checks that make a commit safe.
    4. run          - steps several transactions in an exact order and retries refused ones.
    5. count_wrong  - tries every order two transactions can mix in, and counts the wrong results.

Terms used below:
    version   - one committed value of a key, stamped with the number of the commit that wrote it.
    snapshot  - the database as it was at one commit number.
    conflict  - the database refuses a commit, because it could lead to a wrong result.
    serial    - one transaction at a time, with no mixing. The definition of a right answer.

SIMPLIFICATION: a transaction checks for conflicts once, when it commits, and never waits.
PostgreSQL takes a lock on each row it writes, so a second writer waits there instead. Nothing is
saved to disk either: surviving a crash is chapter 11's job.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Iterable
from enum import IntEnum
from itertools import combinations
from typing import Any, NamedTuple


class Isolation(IntEnum):
    READ_UNCOMMITTED = 1  # sees writes that others haven't committed, and may yet cancel
    READ_COMMITTED = 2  # each read sees the newest committed value at that moment
    SNAPSHOT = 3  # every read sees the moment the transaction began
    SERIALIZABLE = 4  # the result is always one that some serial order would give


class Conflict(Exception):
    """The commit was refused and nothing was saved. Run the transaction again."""


class Rollback(Exception):
    """Raised by a program to cancel its own transaction."""


class Database:
    def __init__(self, data: dict[str, Any]) -> None:
        # Old versions are kept, so a snapshot can be read while others write. Nobody waits.
        self._versions = {key: [(0, value)] for key, value in data.items()}
        self.last_commit = 0
        self.active: list[Transaction] = []

    def begin(self, level: Isolation) -> Transaction:
        self.active.append(Transaction(self, Isolation(level)))
        return self.active[-1]

    def read(self, key: str, as_of: int) -> Any:
        """The newest value committed at or before commit number `as_of`, or None."""
        versions = self._versions.get(key, [])
        return next((value for number, value in reversed(versions) if number <= as_of), None)

    def keys(self) -> list[str]:
        return list(self._versions)

    def changed_since(self, key: str, commit: int) -> bool:
        return key in self._versions and self._versions[key][-1][0] > commit

    def save(self, writes: dict[str, Any]) -> None:
        self.last_commit += 1  # one number for the whole group: all of it appears at once
        for key, value in writes.items():
            self._versions.setdefault(key, []).append((self.last_commit, value))

    def state(self) -> dict[str, Any]:
        return {key: versions[-1][1] for key, versions in self._versions.items()}


class Transaction:
    """Start one with Database.begin. After commit or rollback, don't use it again."""

    def __init__(self, db: Database, level: Isolation) -> None:
        self.db, self.level = db, level
        self.start = db.last_commit
        self._writes: dict[str, Any] = {}  # private until commit, so rollback just drops them
        self._read_keys: set[str] = set()
        self._scanned: list[str] = []

    def get(self, key: str) -> Any:
        self._read_keys.add(key)
        return self._see(key)

    def scan(self, prefix: str) -> dict[str, Any]:
        """Every key that starts with `prefix`, like SELECT ... WHERE. Skips missing values."""
        self._scanned.append(prefix)  # remember the question, not only the rows it returned
        keys = {key for txn in self.db.active for key in txn._writes} | set(self.db.keys())
        found = {key: self._see(key) for key in sorted(keys) if key.startswith(prefix)}
        return {key: value for key, value in found.items() if value is not None}

    def put(self, key: str, value: Any) -> None:
        self._writes[key] = value

    def _see(self, key: str) -> Any:
        if key in self._writes:
            return self._writes[key]  # you always see your own writes
        if self.level == Isolation.READ_UNCOMMITTED:
            for other in reversed(self.db.active):
                if key in other._writes:
                    return other._writes[key]  # a dirty read: this may never be committed
        old = self.level >= Isolation.SNAPSHOT
        return self.db.read(key, self.start if old else self.db.last_commit)

    def commit(self) -> None:
        self.db.active.remove(self)
        if self._must_refuse():
            raise Conflict("data this transaction used has changed since it began; run it again")
        if self._writes:
            self.db.save(self._writes)

    def rollback(self) -> None:
        self.db.active.remove(self)

    def _must_refuse(self) -> bool:
        def changed(key: str) -> bool:
            return self.db.changed_since(key, self.start)

        if self.level < Isolation.SNAPSHOT or not self._writes:
            return False  # a snapshot that only reads is right as of its start: nothing to check
        if any(map(changed, self._writes)):
            return True  # both wrote the same key: committing would erase the other's change
        if self.level < Isolation.SERIALIZABLE:
            return False
        # Our writes were decided from what we read. If any of it changed, the decision is stale.
        # A new key counts if it matches a scan, even though there was no row to read back then.
        return any(map(changed, self._read_keys)) or any(
            changed(key) for key in self.db.keys() if key.startswith(tuple(self._scanned)))


# A program is a generator: it yields wherever another transaction may run in between, and what
# it returns is what it tells the user. Its transaction commits when it returns.
Program = Callable[[Transaction], Generator[None, None, Any]]


class Outcome(NamedTuple):
    state: dict[str, Any]  # what the database holds at the end
    reports: list[Any]  # what each program told its user (None if it rolled back)
    retries: int


def run(db: Database, programs: list[Program], level: Isolation,
        schedule: Iterable[int]) -> Outcome:
    """Run one step of programs[i] for each i in `schedule`, then finish the rest one by one.

    A refused program is started again from the beginning, so it makes its decision afresh.
    """
    reports: list[Any] = [None] * len(programs)
    running: dict[int, tuple[Transaction, Generator]] = {}
    waiting = set(range(len(programs)))
    retries = 0

    def step(i: int) -> None:
        nonlocal retries
        if i not in running:
            txn = db.begin(level)  # begins at its first step, not when it was queued
            try:
                running[i] = txn, programs[i](txn)
            except BaseException:
                txn.rollback()  # the program failed before it could join the running set
                raise
        txn, program = running[i]
        try:
            next(program)
            return
        except StopIteration as finished:
            try:
                txn.commit()
                reports[i] = finished.value
            except Conflict:
                retries += 1
                del running[i]  # still waiting, so its next step starts it again
                return
        except Rollback:
            txn.rollback()
        waiting.discard(i)

    try:
        for i in schedule:
            if i in waiting:
                step(i)
        for i in sorted(waiting):
            while i in waiting:
                step(i)
    finally:
        # A crash stops the whole schedule, including programs paused at a yield.
        for txn, _ in running.values():
            if txn in db.active:
                txn.rollback()
    return Outcome(db.state(), reports, retries)


def every_schedule(first: int, second: int) -> Iterable[list[int]]:
    """Every order in which `first` steps of program 0 can mix with `second` of program 1."""
    for turns in combinations(range(first + second), first):
        yield [0 if turn in turns else 1 for turn in range(first + second)]


def count_steps(data: dict[str, Any], program: Program) -> int:
    """How many steps a program takes alone: one per yield, plus the last, which commits."""
    steps = 1
    try:
        for _ in program(Database(data).begin(Isolation.SERIALIZABLE)):
            steps += 1
    except Rollback:
        pass  # cancelling is a last step too
    return steps


def count_wrong(data: dict[str, Any], first: Program, second: Program,
                level: Isolation) -> tuple[int, int]:
    """(schedules with a wrong result, all schedules) for two programs started together.

    "Wrong" needs no rule per bug. A result is right if running the two one after the other, in
    either order, could have given it: the same final data, and the same answers to both users.
    """
    def result(programs: list[Program], schedule: Iterable[int]) -> tuple[dict, list]:
        state, reports, _ = run(Database(data), programs, level, schedule)
        return state, reports

    state, reports = result([second, first], [])  # an empty schedule means one by one
    right = [result([first, second], []), (state, reports[::-1])]
    schedules = list(every_schedule(count_steps(data, first), count_steps(data, second)))
    wrong = sum(result([first, second], schedule) not in right for schedule in schedules)
    return wrong, len(schedules)
