"""Event sourcing: store what happened, not just the current state.

A normal table stores the latest balance: 70. If it's wrong, you can't tell why, and the old
values are gone. *Event sourcing* stores every change as an immutable *event* (Opened,
Deposited 100, Withdrew 30) in an append-only log, and computes the current state by replaying
them. The history isn't a side table: it IS the data.

Reading order:
    1. Event, EventStore  - append-only streams with optimistic concurrency.
    2. Account            - turns events into state (apply) and commands into events (withdraw).
    3. SnapshotStore      - saved states, so rebuilding doesn't replay every event ever.

Terms used below:
    stream     - the events of one thing (one bank account), in order.
    version    - how many events a stream has. Event n has version n.
    expected version - "I decided this based on version 4". If someone appended since, the
                       append is refused, so decisions are never made on stale state.
    projection - a read-optimised view built by replaying events (a "materialised view").
"""

from __future__ import annotations

import math
from collections.abc import Collection
from dataclasses import dataclass, field, replace


@dataclass(frozen=True)  # frozen: an event, once written, never changes
class Event:
    stream: str
    version: int
    kind: str
    amount: int = 0


class ConcurrencyError(Exception):
    """The stream changed since you read it. Re-read and decide again."""


ACCOUNT_KINDS = ("Opened", "Deposited", "Withdrew")  # every kind Account.apply can replay


class EventStore:
    def __init__(self, kinds: Collection[str] = ACCOUNT_KINDS) -> None:
        self.kinds = frozenset(kinds)  # the kinds this store's readers know how to replay
        self._streams: dict[str, list[Event]] = {}

    def append(self, stream: str, kind: str, amount: int, expected_version: int | None) -> Event:
        """Add one event. expected_version=None skips the concurrency check (see the demo)."""
        # Append-only means a bad event can never be taken back, and one a reader can't
        # replay breaks that stream for good. So check it BEFORE it becomes a fact.
        if kind not in self.kinds:
            raise ValueError(f"unknown event kind {kind!r}, expected one of {sorted(self.kinds)}")
        if isinstance(amount, bool) or not math.isfinite(amount) or amount < 0:
            raise ValueError(f"amount must be a finite number >= 0, got {amount!r}")
        events = self._streams.setdefault(stream, [])
        if expected_version is not None and len(events) != expected_version:
            raise ConcurrencyError(f"{stream}: expected version {expected_version}, "
                                   f"found {len(events)}")
        event = Event(stream, len(events) + 1, kind, amount)
        events.append(event)
        return event

    def read(self, stream: str, after_version: int = 0) -> list[Event]:
        if after_version < 0:
            raise ValueError(f"after_version must be >= 0, got {after_version}")
        return list(self._streams.get(stream, [])[after_version:])


@dataclass
class Account:
    """Current state, derived entirely from events. Never saved directly."""
    balance: int = 0
    is_open: bool = False
    version: int = 0
    events_applied: int = field(default=0, compare=False)  # to show replay cost in the demo

    def apply(self, event: Event) -> None:
        # The only place state changes. Replaying the same events always gives the same state.
        if event.kind == "Opened":
            self.is_open = True
        elif event.kind == "Deposited":
            self.balance += event.amount
        elif event.kind == "Withdrew":
            self.balance -= event.amount
        else:  # skipping an unknown event would replay history wrong, silently
            raise ValueError(f"unknown event kind {event.kind!r} at version {event.version}")
        self.version = event.version
        self.events_applied += 1

    @classmethod
    def load(cls, store: EventStore, stream: str, upto_version: int | None = None,
             snapshot: Account | None = None) -> Account:
        """Replay events (optionally starting from a snapshot, optionally stopping early)."""
        # A snapshot after the target already includes events beyond it.
        if snapshot is not None and (upto_version is None or snapshot.version <= upto_version):
            account = Account(snapshot.balance, snapshot.is_open, snapshot.version)
        else:
            account = Account()
        for event in store.read(stream, after_version=account.version):
            if upto_version is not None and event.version > upto_version:
                break  # time travel: the state as it was at upto_version
            account.apply(event)
        return account

    def withdraw(self, store: EventStore, stream: str, amount: int) -> Event:
        """A command: check the rules against current state, then record the decision."""
        if not self.is_open:  # the store accepts any stream: the account rules live here
            raise ValueError(f"account {stream!r} is not open, so nothing can be withdrawn")
        if isinstance(amount, bool) or not math.isfinite(amount) or amount <= 0:
            raise ValueError(f"amount must be a finite positive number, got {amount!r}")
        if amount > self.balance:
            raise ValueError(f"insufficient funds: balance {self.balance}, asked {amount}")
        return store.append(stream, "Withdrew", amount, expected_version=self.version)


class SnapshotStore:
    """Saved Account states. A cache: deleting every snapshot loses nothing but speed."""

    def __init__(self, every: int) -> None:
        if not isinstance(every, int) or isinstance(every, bool) or every < 1:
            raise ValueError(f"every must be a whole number >= 1, got {every!r}")
        self.every = every
        self._latest: dict[str, Account] = {}

    def maybe_save(self, stream: str, account: Account) -> None:
        saved = self._latest.get(stream)
        if saved is not None and account.version <= saved.version:
            return  # never trade a newer snapshot for an older state
        last = saved.version if saved is not None else 0
        if account.version - last >= self.every:
            self._latest[stream] = Account(account.balance, account.is_open, account.version)

    def latest(self, stream: str) -> Account | None:
        # A caller may apply more events without changing the saved snapshot.
        saved = self._latest.get(stream)
        return replace(saved) if saved is not None else None
