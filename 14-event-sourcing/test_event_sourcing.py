"""Tests for event_sourcing.py."""

from __future__ import annotations

import unittest

from event_sourcing import (ACCOUNT_KINDS, Account, ConcurrencyError, Event, EventStore,
                            SnapshotStore)


def opened_with(store: EventStore, stream: str, *deposits: int) -> Account:
    store.append(stream, "Opened", 0, expected_version=0)
    for deposit in deposits:
        store.append(stream, "Deposited", deposit, expected_version=None)
    return Account.load(store, stream)


class EventStoreTest(unittest.TestCase):
    def test_versions_count_up_per_stream(self) -> None:
        store = EventStore()
        self.assertEqual(store.append("a", "Opened", 0, expected_version=0).version, 1)
        self.assertEqual(store.append("a", "Deposited", 5, expected_version=1).version, 2)
        self.assertEqual(store.append("b", "Opened", 0, expected_version=0).version, 1)

    def test_a_stale_expected_version_is_refused(self) -> None:
        store = EventStore()
        store.append("a", "Opened", 0, expected_version=0)
        with self.assertRaises(ConcurrencyError):
            store.append("a", "Deposited", 5, expected_version=0)
        self.assertEqual(len(store.read("a")), 1)

    def test_events_cannot_be_changed(self) -> None:
        event = EventStore().append("a", "Opened", 0, expected_version=0)
        with self.assertRaises(AttributeError):
            event.amount = 999  # type: ignore[misc]

    def test_unknown_streams_are_empty(self) -> None:
        self.assertEqual(EventStore().read("nope"), [])

    def test_an_event_no_reader_can_replay_is_refused_before_it_is_stored(self) -> None:
        # Regression for #40: a typo'd kind was stored for good, and the account could never
        # be loaded again. A negative amount turned a deposit into an unchecked withdrawal.
        store = EventStore()
        store.append("a", "Opened", 0, expected_version=0)
        for kind, amount in (("Deposit", 50), ("Deposited", -50)):
            with self.subTest(kind=kind, amount=amount), self.assertRaises(ValueError):
                store.append("a", kind, amount, expected_version=1)
        self.assertEqual(len(store.read("a")), 1)  # nothing was stored
        self.assertEqual(Account.load(store, "a").balance, 0)  # and it still loads

    def test_a_store_accepts_the_kinds_it_is_given(self) -> None:
        store = EventStore(kinds=("Requested", "Succeeded"))
        self.assertEqual(store.append("p", "Requested", 100, expected_version=0).version, 1)
        with self.assertRaises(ValueError):
            store.append("p", "Deposited", 100, expected_version=1)

    def test_account_replays_exactly_the_kinds_the_store_accepts(self) -> None:
        # The two lists must never disagree, or the store would accept an unreplayable event.
        for kind in ACCOUNT_KINDS:
            Account().apply(Event("a", 1, kind, 1))
        with self.assertRaises(ValueError):
            Account().apply(Event("a", 1, "Stolen", 1))


class AccountTest(unittest.TestCase):
    def test_state_is_the_fold_of_the_events(self) -> None:
        store = EventStore()
        account = opened_with(store, "a", 100, 50)
        account.withdraw(store, "a", 30)
        reloaded = Account.load(store, "a")
        self.assertEqual((reloaded.balance, reloaded.version, reloaded.is_open), (120, 4, True))

    def test_an_unknown_event_kind_stops_the_replay(self) -> None:
        # Skipping it would give a wrong state that looks right; failing loudly is the only safe
        # choice for history you can't change. Here a newer version of the app, which knows
        # "Refunded", wrote the event, and this older code reads it.
        store = EventStore(kinds=ACCOUNT_KINDS + ("Refunded",))
        store.append("acct", "Opened", 0, expected_version=0)
        store.append("acct", "Refunded", 10, expected_version=1)
        with self.assertRaises(ValueError):
            Account.load(store, "acct")

    def test_time_travel_stops_at_a_version(self) -> None:
        store = EventStore()
        opened_with(store, "a", 100, 50, 25)
        self.assertEqual(Account.load(store, "a", upto_version=2).balance, 100)
        self.assertEqual(Account.load(store, "a", upto_version=3).balance, 150)

    def test_withdraw_refuses_more_than_the_balance(self) -> None:
        store = EventStore()
        account = opened_with(store, "a", 10)
        with self.assertRaises(ValueError):
            account.withdraw(store, "a", 11)
        with self.assertRaises(ValueError):
            account.withdraw(store, "a", 0)

    def test_non_finite_and_bool_amounts_raise_value_error(self) -> None:
        store = EventStore()
        account = opened_with(store, "a", 100)
        for bad in (float("nan"), float("inf"), float("-inf"), True, False):
            with self.subTest(amount=bad):
                with self.assertRaises(ValueError):
                    store.append("a", "Deposited", bad, expected_version=2)  # type: ignore
                with self.assertRaises(ValueError):
                    account.withdraw(store, "a", bad)  # type: ignore
        self.assertEqual(Account.load(store, "a").balance, 100)

    def test_an_account_that_was_never_opened_cannot_withdraw(self) -> None:
        store = EventStore()
        store.append("ghost", "Deposited", 50, expected_version=0)  # no "Opened" event
        account = Account.load(store, "ghost")
        with self.assertRaises(ValueError):
            account.withdraw(store, "ghost", 20)
        self.assertEqual([e.kind for e in store.read("ghost")], ["Deposited"])

    def test_two_decisions_on_the_same_version_cannot_both_be_written(self) -> None:
        store = EventStore()
        first = opened_with(store, "a", 70)
        second = Account.load(store, "a")
        first.withdraw(store, "a", 60)
        with self.assertRaises(ConcurrencyError):
            second.withdraw(store, "a", 60)
        self.assertEqual(Account.load(store, "a").balance, 10)


class SnapshotTest(unittest.TestCase):
    def test_editing_a_loaded_snapshot_does_not_change_replay(self) -> None:
        store, snapshots = EventStore(), SnapshotStore(every=2)
        self.assertIsNone(snapshots.latest("a"))
        snapshots.maybe_save("a", opened_with(store, "a", 100))
        account = snapshots.latest("a")
        self.assertIsNotNone(account)
        account.balance = 0
        restored = Account.load(store, "a", snapshot=snapshots.latest("a"))
        self.assertEqual(restored, Account.load(store, "a"))
        self.assertEqual(restored.events_applied, 0)

    def test_applying_an_event_does_not_advance_the_saved_snapshot(self) -> None:
        store, snapshots = EventStore(), SnapshotStore(every=2)
        original = opened_with(store, "a", 100)
        snapshots.maybe_save("a", original)
        account = snapshots.latest("a")
        self.assertIsNotNone(account)
        account.apply(store.append("a", "Deposited", 25, expected_version=2))
        self.assertEqual(account, Account.load(store, "a"))
        self.assertEqual(snapshots.latest("a"), original)

    def test_batched_events_still_produce_snapshots(self) -> None:
        # Regression for #210: the exact-multiple rule skipped every snapshot when events
        # arrived in batches of 3 with every=10.
        store, snapshots = EventStore(), SnapshotStore(every=10)
        live = opened_with(store, "a")
        for _ in range(20):
            for _ in range(3):
                live.apply(store.append("a", "Deposited", 1, expected_version=live.version))
            snapshots.maybe_save("a", live)
        snapshot = snapshots.latest("a")
        self.assertIsNotNone(snapshot)
        # Never more than every events plus one batch of 3 to replay from the snapshot.
        self.assertLessEqual(live.version - snapshot.version, 10 + 3)
        self.assertEqual(Account.load(store, "a", snapshot=snapshot), live)

    def test_an_older_account_does_not_replace_a_newer_snapshot(self) -> None:
        snapshots = SnapshotStore(every=10)
        snapshots.maybe_save("b", Account(balance=2, is_open=True, version=20))
        snapshots.maybe_save("b", Account(balance=1, is_open=True, version=10))
        self.assertEqual(snapshots.latest("b"), Account(balance=2, is_open=True, version=20))


    def test_loading_from_a_snapshot_gives_the_same_state_with_less_replay(self) -> None:
        store, snapshots = EventStore(), SnapshotStore(every=10)
        live = opened_with(store, "a")
        for _ in range(25):
            live.apply(store.append("a", "Deposited", 2, expected_version=live.version))
            snapshots.maybe_save("a", live)
        full = Account.load(store, "a")
        fast = Account.load(store, "a", snapshot=snapshots.latest("a"))
        self.assertEqual(full, fast)  # same balance, open flag and version
        self.assertEqual((full.events_applied, fast.events_applied), (26, 6))

    def test_loading_at_a_version_with_a_snapshot(self) -> None:
        store, snapshots = EventStore(), SnapshotStore(every=3)
        live = opened_with(store, "a", 100, 50)
        snapshots.maybe_save("a", live)
        snapshot = snapshots.latest("a")
        self.assertIsNotNone(snapshot)
        store.append("a", "Withdrew", 30, expected_version=3)
        store.append("a", "Deposited", 25, expected_version=4)

        for version, events_applied in ((0, 0), (2, 2), (3, 0), (4, 1)):
            with self.subTest(version=version):
                expected = Account.load(store, "a", upto_version=version)
                actual = Account.load(store, "a", upto_version=version, snapshot=snapshot)
                self.assertEqual(actual, expected)
                self.assertEqual(actual.events_applied, events_applied)

    def test_bad_interval_raises(self) -> None:
        for bad in (0, -1, 1.5, float("nan"), float("inf"), True, False):
            with self.subTest(every=bad):
                with self.assertRaises(ValueError):
                    SnapshotStore(every=bad)  # type: ignore

    def test_negative_after_version_raises(self) -> None:
        store = EventStore()
        store.append("a", "Opened", 0, 0)
        with self.assertRaises(ValueError):
            store.read("a", after_version=-1)


if __name__ == "__main__":
    unittest.main()
