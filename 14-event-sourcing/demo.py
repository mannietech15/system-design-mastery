"""Demo: a bank account stored as events: history, time travel, a race, and snapshots.

SIMULATION: the event store is an in-memory list per account, and the "two servers" are two
objects in one process. Output is the same on every run.
"""

from __future__ import annotations

from event_sourcing import Account, ConcurrencyError, EventStore, SnapshotStore

WITHDRAW = 60  # what each of the two racing servers tries to take out
EVENTS, SNAPSHOT_EVERY = 10_436, 1000  # deliberately not a multiple of the interval


def main() -> None:
    print("SIMULATION: an in-memory event store; two 'servers' are two objects in one process")
    print()
    store = EventStore()
    stream = "account-7"
    store.append(stream, "Opened", 0, expected_version=0)
    store.append(stream, "Deposited", 100, expected_version=1)
    store.append(stream, "Withdrew", 30, expected_version=2)
    store.append(stream, "Deposited", 50, expected_version=3)
    store.append(stream, "Withdrew", 50, expected_version=4)
    account = Account.load(store, stream)
    print("[1/4] The stored events, and the state they add up to")
    for event in store.read(stream):
        print(f"      v{event.version}  {event.kind:<10}{event.amount:>5}")
    print(f"      replayed -> balance {account.balance} at version {account.version}")
    print()

    then = Account.load(store, stream, upto_version=4)
    print(f"[2/4] Time travel: the balance as of version 4 was {then.balance}. A normal table")
    print("      that stores only the latest balance can't answer that.")
    print()

    print(f"[3/4] Two servers both read version {account.version} (balance {account.balance}) "
          f"and both try to withdraw {WITHDRAW}")
    finals = {}
    for label, check in (("no version check", False), ("expected_version check", True)):
        race = EventStore()
        for kind, amount in [(e.kind, e.amount) for e in store.read(stream)]:
            race.append(stream, kind, amount, expected_version=None)
        server_a, server_b = Account.load(race, stream), Account.load(race, stream)
        outcomes = []
        for name, view in (("A", server_a), ("B", server_b)):
            try:
                if check:
                    view.withdraw(race, stream, WITHDRAW)
                else:
                    race.append(stream, "Withdrew", WITHDRAW, expected_version=None)
                outcomes.append(f"{name} ok")
            except ConcurrencyError:
                retry = Account.load(race, stream)  # re-read and decide again
                try:
                    retry.withdraw(race, stream, WITHDRAW)
                    outcomes.append(f"{name} ok after retry")
                except ValueError:
                    outcomes.append(f"{name} refused on retry (balance {retry.balance})")
        final = finals[check] = Account.load(race, stream).balance
        print(f"      {label:<24}{', '.join(outcomes)} -> balance {final}")
    print()

    long_stream = "account-busy"
    long_store, snapshots = EventStore(), SnapshotStore(every=SNAPSHOT_EVERY)
    long_store.append(long_stream, "Opened", 0, expected_version=0)
    live = Account.load(long_store, long_stream)
    for _ in range(EVENTS):
        live.apply(long_store.append(long_stream, "Deposited", 1, expected_version=live.version))
        snapshots.maybe_save(long_stream, live)
    full = Account.load(long_store, long_stream)
    fast = Account.load(long_store, long_stream, snapshot=snapshots.latest(long_stream))
    print(f"[4/4] An account with {full.version:,} events. Rebuilding its state:")
    print(f"      from the first event:     replayed {full.events_applied:,} events -> "
          f"balance {full.balance:,}")
    print(f"      from the latest snapshot: replayed {fast.events_applied:,} events -> "
          f"balance {fast.balance:,}")
    print()
    print("RESULT: the balance was always derived from events, so history and time travel came")
    cut = f"{full.events_applied:,} events to {fast.events_applied:,}."
    if finals[False] < 0:
        print("        free. Without a version check two withdrawals overdrew the account; "
              "with one,")
        print("        the second was re-decided and refused. Snapshots cut a rebuild from")
        print(f"        {cut}")
    else:
        print(f"        free. Both withdrawals fit, so the version check only made B re-read "
              f"(balance {finals[True]}).")
        print(f"        Snapshots cut a rebuild from {cut}")

if __name__ == "__main__":
    main()
