"""Tests for transactions.py. Run with:  python -m unittest"""

from __future__ import annotations

import random
import unittest
from itertools import permutations

from transactions import (Conflict, Database, Isolation, Program, Rollback, count_steps,
                          count_wrong, every_schedule, run)

UNCOMMITTED, COMMITTED = Isolation.READ_UNCOMMITTED, Isolation.READ_COMMITTED
SNAPSHOT, SERIALIZABLE = Isolation.SNAPSHOT, Isolation.SERIALIZABLE


def add(key: str, amount: int) -> Program:
    def program(txn):
        value = txn.get(key)
        yield
        txn.put(key, value + amount)
        yield
        return value
    return program


class TransactionTest(unittest.TestCase):
    def test_a_commit_saves_every_write_at_once(self) -> None:
        db = Database({"a": 1, "b": 1})
        txn = db.begin(COMMITTED)
        txn.put("a", 2)
        txn.put("b", 2)
        self.assertEqual(db.state(), {"a": 1, "b": 1})
        txn.commit()
        self.assertEqual((db.state(), db.last_commit), ({"a": 2, "b": 2}, 1))

    def test_a_rollback_saves_nothing(self) -> None:
        db = Database({"a": 1})
        txn = db.begin(SERIALIZABLE)
        txn.put("a", 2)
        txn.rollback()
        self.assertEqual((db.state(), db.last_commit, db.active), ({"a": 1}, 0, []))

    def test_you_see_your_own_writes_at_every_level(self) -> None:
        for level in Isolation:
            with self.subTest(level=level.name):
                txn = Database({"a": 1}).begin(level)
                txn.put("a", 2)
                txn.put("b", 3)
                self.assertEqual((txn.get("a"), txn.scan("")), (2, {"a": 2, "b": 3}))

    def test_a_missing_key_reads_as_none_and_scans_skip_it(self) -> None:
        txn = Database({"seat:1": "booked", "seat:2": None, "row:1": "x"}).begin(SNAPSHOT)
        self.assertIsNone(txn.get("nope"))
        self.assertEqual(txn.scan("seat:"), {"seat:1": "booked"})

    def test_what_each_level_sees_of_another_transaction(self) -> None:
        # (while the other is still running, after it commits)
        expected = {UNCOMMITTED: (2, 2), COMMITTED: (1, 2), SNAPSHOT: (1, 1), SERIALIZABLE: (1, 1)}
        for level, seen in expected.items():
            with self.subTest(level=level.name):
                db = Database({"a": 1})
                reader, writer = db.begin(level), db.begin(COMMITTED)
                writer.put("a", 2)
                during = reader.get("a")
                writer.commit()
                self.assertEqual((during, reader.get("a")), seen)
                self.assertEqual(reader.scan("a"), {"a": seen[1]})

    def test_an_unknown_level_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            Database({}).begin(9)


class ConflictTest(unittest.TestCase):
    def test_the_second_writer_of_a_key_is_refused_and_saves_nothing(self) -> None:
        for level in (SNAPSHOT, SERIALIZABLE):
            with self.subTest(level=level.name):
                db = Database({"a": 1, "b": 1})
                first, second = db.begin(level), db.begin(level)
                first.put("a", 2)
                second.put("a", 3)
                second.put("b", 3)
                first.commit()
                with self.assertRaises(Conflict):
                    second.commit()
                self.assertEqual((db.state(), db.active), ({"a": 2, "b": 1}, []))

    def test_only_serializable_checks_what_was_read(self) -> None:
        for level, refused in ((COMMITTED, False), (SNAPSHOT, False), (SERIALIZABLE, True)):
            with self.subTest(level=level.name):
                db = Database({"a": 1})
                txn, other = db.begin(level), db.begin(level)
                txn.get("a")
                txn.put("b", 1)
                other.put("a", 2)
                other.commit()
                if refused:
                    self.assertRaises(Conflict, txn.commit)
                else:
                    txn.commit()

    def test_a_new_row_conflicts_only_with_a_scan_that_would_have_found_it(self) -> None:
        for new_key, refused in (("seat:9", True), ("meal:9", False)):
            with self.subTest(new_key=new_key):
                db = Database({})
                txn, other = db.begin(SERIALIZABLE), db.begin(SERIALIZABLE)
                self.assertEqual(txn.scan("seat:"), {})
                txn.put("count", 0)
                other.put(new_key, "booked")
                other.commit()
                if refused:
                    self.assertRaises(Conflict, txn.commit)
                else:
                    txn.commit()

    def test_a_transaction_that_only_reads_is_never_refused(self) -> None:
        db = Database({"a": 1})
        reader, writer = db.begin(SERIALIZABLE), db.begin(SERIALIZABLE)
        writer.put("a", 2)
        writer.commit()
        self.assertEqual(reader.get("a"), 1)
        reader.commit()


class RunTest(unittest.TestCase):
    def test_crash_rolls_back_every_unfinished_program(self) -> None:
        error = RuntimeError("program failed")

        def crashes(txn):
            txn.put("balance", 999)
            yield
            raise error

        for programs, schedule in [([crashes], [0, 0]), ([crashes, add("b", 1)], [0, 1, 1])]:
            with self.subTest(schedule=schedule):
                db = Database({"balance": 10, "b": 0})
                with self.assertRaises(RuntimeError) as caught:
                    run(db, programs, UNCOMMITTED, schedule)
                self.assertIs(caught.exception, error)
                self.assertEqual(db.active, [])
                self.assertEqual(db.begin(UNCOMMITTED).get("balance"), 10)

    def test_crash_leaves_other_transactions_and_completed_commits_alone(self) -> None:
        def fails_to_start(txn):
            raise ValueError("cannot start")

        db = Database({"a": 1})
        outside = db.begin(COMMITTED)
        with self.assertRaises(ValueError):
            run(db, [add("a", 2), fails_to_start], COMMITTED, [])
        self.assertEqual(db.active, [outside])
        self.assertEqual(db.state(), {"a": 3})

    def test_a_refused_program_runs_again_with_fresh_reads(self) -> None:
        outcome = run(Database({"a": 0}), [add("a", 1), add("a", 10)], SNAPSHOT, [0, 1, 0, 1, 0, 1])
        self.assertEqual(outcome, ({"a": 11}, [0, 1], 1))

    def test_a_program_that_rolls_back_is_not_run_again(self) -> None:
        def cancelled(txn):
            txn.put("a", 99)
            yield
            raise Rollback
        outcome = run(Database({"a": 0}), [cancelled, add("a", 1)], SERIALIZABLE, [0, 1])
        self.assertEqual(outcome, ({"a": 1}, [None, 0], 0))
        self.assertEqual(count_steps({"a": 0}, cancelled), 2)

    def test_every_schedule_lists_each_order_once(self) -> None:
        schedules = [tuple(schedule) for schedule in every_schedule(3, 2)]
        self.assertEqual(sorted(schedules), sorted(set(permutations([0, 0, 0, 1, 1]))))

    def test_no_programs_changes_nothing(self) -> None:
        self.assertEqual(run(Database({"a": 1}), [], SERIALIZABLE, []), ({"a": 1}, [], 0))


class IsolationTest(unittest.TestCase):
    """The property the chapter teaches."""

    def test_a_lost_update_needs_an_overlap_and_snapshot_stops_it(self) -> None:
        wrong = [count_wrong({"a": 0}, add("a", 1), add("a", 10), level) for level in Isolation]
        # Read committed is right only in the 2 orders with no overlap at all.
        self.assertEqual(wrong[1:], [(18, 20), (0, 20), (0, 20)])

    def test_serializable_is_always_right_for_random_transactions(self) -> None:
        rng = random.Random(28)
        wrong = dict.fromkeys(Isolation, 0)
        for _ in range(250):
            data = {f"k{n}": rng.randrange(5) for n in range(rng.randrange(1, 4))}
            programs = [random_program(rng) for _ in range(3)]
            schedule = [i for i in range(3) for _ in range(5)]
            rng.shuffle(schedule)
            for level in Isolation:
                state, reports, _ = run(Database(data), programs, level, schedule)
                wrong[level] += not possible_one_at_a_time(data, programs, state, reports)
        self.assertEqual(wrong[SERIALIZABLE], 0)
        self.assertGreater(min(wrong[level] for level in Isolation if level < SERIALIZABLE), 0)


def random_program(rng: random.Random) -> Program:
    """Four random reads, scans and writes. Each write depends on everything read so far."""
    actions = [(rng.choice(("get", "scan", "put", "put")), f"k{rng.randrange(4)}")
               for _ in range(4)]

    def program(txn):
        seen = []
        for number, (action, key) in enumerate(actions):
            if action == "get":
                seen.append(txn.get(key))
            elif action == "scan":
                seen.append(sorted(txn.scan("k").items()))
            else:
                txn.put(key, f"{number} after {seen}")
            yield
        return seen
    return program


def possible_one_at_a_time(data: dict, programs: list[Program], state: dict,
                           reports: list) -> bool:
    for order in permutations(range(len(programs))):
        alone = run(Database(data), [programs[i] for i in order], SERIALIZABLE, [])
        if alone.state == state and alone.reports == [reports[i] for i in order]:
            return True
    return False


if __name__ == "__main__":
    unittest.main()
