from __future__ import annotations

import json
import random
import unittest

from chaos import run_chaos
from kv_store import KVStore, Replica
from linearizability import Op, apply, failing_keys, linearizable, shrink
from idempotency import IdempotencyStore  # importable once kv_store set up the paths
from raft import safety_violations


def op(kind: str, value: str | None, invoked: int, returned: int | None,
       key: str = "k", client: int = 0) -> Op:
    return Op(client, kind, key, value, invoked, returned)


def recursive_linearizable(ops: list[Op]) -> bool:
    """The original checker, kept here to compare answers on short histories."""
    ops = [op for op in ops if not (op.kind == "get" and op.returned is None)]
    must_finish = sum(1 << i for i, op in enumerate(ops) if op.returned is not None)
    failed: set[tuple[int, str | None]] = set()

    def search(done: int, value: str | None) -> bool:
        if done & must_finish == must_finish:
            return True
        if (done, value) in failed:
            return False
        left = [i for i in range(len(ops)) if not done >> i & 1]
        first_return = min((ops[i].returned for i in left if ops[i].returned is not None),
                           default=None)
        for i in left:
            op = ops[i]
            if first_return is not None and op.invoked > first_return:
                continue
            if op.kind == "get" and op.value != value:
                continue
            if search(done | 1 << i, apply(op, value)):
                return True
        failed.add((done, value))
        return False

    return search(0, None)


class CheckerTest(unittest.TestCase):
    def test_long_history_of_sequential_writes(self) -> None:
        history = [op("set", str(i), 2 * i, 2 * i + 1) for i in range(5_000)]
        self.assertTrue(linearizable(history))

    def test_small_histories_match_the_recursive_checker(self) -> None:
        rng = random.Random(42)
        outcomes = set()
        for _ in range(500):
            count = rng.randrange(8)
            # Pair shuffled event numbers so operations can overlap but no two events tie.
            events = list(range(2 * count))
            rng.shuffle(events)
            history = []
            for client in range(count):
                start, end = sorted((events.pop(), events.pop()))
                kind = rng.choice(("set", "append", "get"))
                value = rng.choice((None, "a", "b", "ab") if kind == "get" else ("a", "b"))
                history.append(op(kind, value, start, None if rng.random() < 0.25 else end,
                                  client=client))
            expected = recursive_linearizable(history)
            outcomes.add(expected)
            self.assertEqual(linearizable(history), expected, history)
        self.assertEqual(outcomes, {True, False})

    def test_one_after_another_is_linearizable(self) -> None:
        self.assertTrue(linearizable([op("set", "1,", 1, 2), op("append", "2,", 3, 4),
                                      op("get", "1,2,", 5, 6)]))

    def test_a_stale_read_after_the_write_returned_is_not(self) -> None:
        self.assertFalse(linearizable([op("set", "1,", 1, 2), op("set", "2,", 3, 4),
                                       op("get", "1,", 5, 6)]))

    def test_overlapping_operations_may_go_either_way(self) -> None:
        # The read overlaps the write, so seeing the old OR the new value is fine.
        for seen in ("1,", "2,"):
            self.assertTrue(linearizable([op("set", "1,", 1, 2), op("set", "2,", 3, 6),
                                          op("get", seen, 4, 5)]))

    def test_a_pending_write_may_or_may_not_have_happened(self) -> None:
        for seen in (None, "1,"):
            self.assertTrue(linearizable([op("set", "1,", 1, None), op("get", seen, 2, 3)]))

    def test_but_it_cannot_happen_before_it_was_invoked(self) -> None:
        self.assertFalse(linearizable([op("get", "1,", 1, 2), op("set", "1,", 3, None)]))

    def test_an_append_applied_twice_is_caught(self) -> None:
        self.assertFalse(linearizable([op("append", "1,", 1, 2), op("get", "1,1,", 3, 4)]))

    def test_keys_are_checked_separately(self) -> None:
        history = [op("set", "1,", 1, 2, key="a"), op("get", None, 3, 4, key="a"),
                   op("set", "2,", 5, 6, key="b"), op("get", "2,", 7, 8, key="b")]
        self.assertEqual(failing_keys(history), ["a"])

    def test_shrink_keeps_the_writes_a_read_saw(self) -> None:
        history = [op("set", "1,", 1, 2), op("set", "9,", 3, 4), op("set", "2,", 5, 6),
                   op("get", "1,", 7, 8)]
        proof = shrink(history)
        self.assertEqual(len(proof), 3)  # one newer write is enough: 9 OR 2, not both
        self.assertEqual((proof[0].value, proof[-1].value), ("1,", "1,"))  # the read kept 1
        with self.assertRaises(ValueError):
            shrink(history[:2])


class StoreTest(unittest.TestCase):
    def ask(self, store: KVStore, kind: str, key: str, text: str | None = None) -> str | None:
        request = store.start(0, kind, key, text)
        while request in store.pending:
            store.tick()
        return store.history[-1].value

    def test_set_append_get_and_every_replica_agrees(self) -> None:
        store = KVStore(shards=3, replicas=3, seed=1)
        self.ask(store, "set", "k", "a,")
        self.ask(store, "append", "k", "b,")
        self.ask(store, "append", "new", "c,")  # append to a missing key starts it
        self.assertEqual(self.ask(store, "get", "k"), "a,b,")
        self.assertEqual(self.ask(store, "get", "new"), "c,")
        self.assertIsNone(self.ask(store, "get", "missing"))
        for _ in range(10):  # followers learn the commit index on the next heartbeat
            store.tick()
        shard = store.ring.node_for("k")
        self.assertEqual({r.data["k"] for r in store.replicas[shard]}, {"a,b,"})

    def test_each_key_lives_on_the_shard_the_ring_names(self) -> None:
        store = KVStore(shards=3, replicas=3, seed=1)
        self.ask(store, "set", "k", "a,")
        for _ in range(10):
            store.tick()
        for shard, replicas in store.replicas.items():
            self.assertEqual("k" in replicas[0].data, shard == store.ring.node_for("k"))

    def test_bad_requests_are_refused(self) -> None:
        store = KVStore(shards=1, replicas=3, seed=1)
        for kind, text in (("get", "x,"), ("set", None), ("delete", None)):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                store.start(0, kind, "k", text)

    def test_bad_store_sizes_are_refused_at_construction(self) -> None:
        for shards, replicas in ((0, 3), (3, 0), (-1, 3), (2.5, 3), (3, 2.5),
                                 (True, 3), (3, True)):
            with self.subTest(shards=shards, replicas=replicas), \
                    self.assertRaises(ValueError):
                KVStore(shards, replicas, seed=1)

    def test_non_text_value_is_refused_before_it_is_queued(self) -> None:
        store = KVStore(shards=1, replicas=3, seed=1)
        self.ask(store, "set", "k", "text")
        for kind in ("set", "append"):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                store.start(1, kind, "k", 123)
        self.assertEqual(store.pending, {})  # nothing was queued or copied to replicas
        self.ask(store, "append", "k", "!")
        self.assertEqual(self.ask(store, "get", "k"), "text!")  # the store still works

    def test_a_write_lost_with_a_cut_off_leader_is_retried_and_applied_once(self) -> None:
        store = KVStore(shards=1, replicas=3, seed=1)
        self.ask(store, "set", "k", "a,")
        group = store.groups["shard-0"]
        [(old, _)] = group.leaders()
        request = store.start(0, "append", "k", "b,")  # in the old leader's log only ...
        first_try = group.logs[old][-1]
        group.partition({old})  # ... which is cut off before its next heartbeat
        for _ in range(60):
            store.tick()
        group.heal()  # the new leader's log wins: the old copy of the append is overwritten
        while request in store.pending:
            store.tick()
        self.assertEqual(self.ask(store, "get", "k"), "a,b,")  # once, not twice
        for _ in range(10):
            store.tick()
        self.assertNotIn(first_try, group.logs[old])
        self.assertGreaterEqual(store.retries, 1)
        self.assertEqual({r.data["k"] for r in store.replicas["shard-0"]}, {"a,b,"})
        self.assertTrue(linearizable(store.history))


class DedupeClockTest(unittest.TestCase):
    """Why the dedupe window counts log entries, not seconds: replicas apply at different
    moments, so a time window can expire a request id on one replica and not another."""

    LOG = [json.dumps({"id": "r1", "op": "append", "key": "k", "value": "x,"}),
           json.dumps({"id": "r2", "op": "append", "key": "k", "value": "y,"}),
           json.dumps({"id": "r1", "op": "append", "key": "k", "value": "x,"})]  # a retry

    def test_a_wall_clock_window_lets_replicas_diverge(self) -> None:
        wall = [0.0]
        fast, slow = Replica(), Replica()
        for replica in (fast, slow):
            replica.sessions = IdempotencyStore(5.0, clock=lambda: wall[0])
        fast.catch_up(self.LOG)  # applies the whole log at once
        slow.catch_up(self.LOG[:2])  # was behind ...
        wall[0] = 10.0
        slow.catch_up(self.LOG)  # ... and reaches the retry after r1 expired
        self.assertEqual((fast.data["k"], slow.data["k"]), ("x,y,", "x,y,x,"))

    def test_the_log_position_window_does_not(self) -> None:
        fast, slow = Replica(), Replica()
        fast.catch_up(self.LOG)
        slow.catch_up(self.LOG[:2])
        slow.catch_up(self.LOG)
        self.assertEqual(fast.data, slow.data)
        self.assertEqual(fast.data["k"], "x,y,")


class ChaosTest(unittest.TestCase):
    def test_chaos_never_breaks_raft_or_the_checker(self) -> None:
        for seed in range(8):
            report = run_chaos(seed)
            store = report.store
            with self.subTest(seed=seed):
                self.assertGreater(report.crashes + report.partitions, 0)
                self.assertEqual(failing_keys(store.history), [])
                self.assertEqual(sum(safety_violations(g) for g in store.groups.values()), 0)
                # A new leader only learns what's committed once it commits an entry of its
                # own term (Raft, section 5.4.2), so read every key once: k0 to k3 cover
                # all three shards. Then every replica has applied the same log.
                for key in ("k0", "k1", "k2", "k3"):
                    request = store.start(9, "get", key)
                    while request in store.pending:
                        store.tick()
                for _ in range(10):
                    store.tick()
                self.assertEqual(failing_keys(store.history), [])
                for replicas in store.replicas.values():  # same log, same data everywhere
                    self.assertEqual(len({json.dumps(r.data, sort_keys=True)
                                          for r in replicas}), 1)

    def test_the_checker_catches_both_bugs(self) -> None:
        # If either flag ever passed every seed, the checker would have no teeth.
        for flags in ({"local_reads": True}, {"dedupe": False}):
            with self.subTest(**flags):
                self.assertTrue(any(failing_keys(run_chaos(seed, **flags).store.history)
                                    for seed in range(12)))


if __name__ == "__main__":
    unittest.main()
