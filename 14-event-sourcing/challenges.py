"""Challenges for chapter 14. Run with:  python challenges.py

These tests fail until you build the features they describe. Edit event_sourcing.py.
Hints are in the README's "Challenges" section.

Challenge 1 - A projection across accounts.
    Add a TotalBalances class: catch_up(store, streams) reads new events from each stream and
    keeps balances[stream] up to date. It must remember how far it has read in each stream, so
    calling catch_up twice never counts an event twice.

Challenge 2 - Upcasting an old event name.
    Years ago, withdrawals were stored as kind "Debit". Stored events never change, so teach
    Account.apply to treat "Debit" exactly like "Withdrew". Old and new streams must give the
    same balance.
"""

from __future__ import annotations

import unittest

import event_sourcing as es


def opened(store: es.EventStore, stream: str, *deposits: int) -> None:
    store.append(stream, "Opened", 0, expected_version=0)
    for amount in deposits:
        store.append(stream, "Deposited", amount, expected_version=None)


class Challenge1Projection(unittest.TestCase):
    def test_tracks_every_stream(self) -> None:
        store = es.EventStore()
        opened(store, "a", 100)
        opened(store, "b", 30, 20)
        view = es.TotalBalances()
        view.catch_up(store, ["a", "b"])
        self.assertEqual(view.balances, {"a": 100, "b": 50})

    def test_catching_up_twice_never_double_counts(self) -> None:
        store = es.EventStore()
        opened(store, "a", 100)
        view = es.TotalBalances()
        view.catch_up(store, ["a"])
        view.catch_up(store, ["a"])
        store.append("a", "Withdrew", 40, expected_version=None)
        view.catch_up(store, ["a"])
        self.assertEqual(view.balances["a"], 60)


class Challenge2Upcasting(unittest.TestCase):
    def test_legacy_debit_events_count_as_withdrawals(self) -> None:
        # Written years ago by the old code, whose store accepted "Debit". New code never
        # writes it, so it stays out of ACCOUNT_KINDS: only apply has to understand it.
        store = es.EventStore(kinds=es.ACCOUNT_KINDS + ("Debit",))
        opened(store, "old", 100)
        store.append("old", "Debit", 30, expected_version=None)
        self.assertEqual(es.Account.load(store, "old").balance, 70)


if __name__ == "__main__":
    unittest.main()
