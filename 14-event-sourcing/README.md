# 14 · Event Sourcing

> Store every change as an immutable event, and compute the current state by replaying them.

![An event stream, replayed state, time travel and a refused concurrent append](../assets/14-event-sourcing.svg)

## The problem

Your `accounts` table says customer 7 has a balance of 70. The customer says it should be 120. Who's right? The table can't tell you: it only has the latest number, and every previous value was overwritten. You can add an audit log next to it, but now there are two sources of truth, and nothing guarantees they agree.

**Event sourcing** turns that around. The source of truth is the list of things that happened (`Opened`, `Deposited 100`, `Withdrew 30`, ...), stored in an append-only log that never changes. The balance is just what you get when you add the events up.

## How it works

**Events, not rows.** Each change is an **event**: a fact in the past tense, with a **version** number within its **stream** (one stream per account). Events are never updated or deleted. A mistake is corrected with a new event (`Refunded 30`), so the mistake and its correction both stay visible.

**State is a fold.** To get an account's current state, start empty and **apply** each event in order. That one function is the only place state changes, so replaying the same events always produces the same state. Stop replaying at version 4 and you get the state *as it was* at version 4: time travel, for free.

**Commands decide, events record.** A request like "withdraw 60" is a **command**. The code loads the current state, checks the rules (enough balance?), and if they pass, appends a `Withdrew 60` event. Then there's a race to handle. Two servers can both load version 5, both see balance 70, both decide "60 is fine", and both append. The fix is **optimistic concurrency**: each append says "I decided this based on version 5", and the store refuses it if the stream has moved on. The loser re-reads and decides again.

**Snapshots.** A busy account might have a million events, and replaying all of them on every request is too slow. Periodically save the state with its version (a **snapshot**). Later, load the snapshot and replay only the events after it. Snapshots are a cache: deleting all of them loses speed, never data.

**Projections.** Different questions want different shapes of data, such as "total deposits per month" or "accounts below zero". A **projection** is a read-only view built by replaying events into whatever shape a query needs. Fix a bug in a projection, rebuild it from the events, and it's correct for the whole history.

## The code

All in [event_sourcing.py](event_sourcing.py):

- [`EventStore.append`](event_sourcing.py#L47-L61): it first refuses an event no reader could replay, an unknown kind or a negative amount ([lines 51-54](event_sourcing.py#L51-L54)), because an append-only store can never take one back. Then the concurrency check, [lines 56-58](event_sourcing.py#L56-L58). `expected_version=None` skips it, which exists only so the demo can show the race.
- [`Account.apply`](event_sourcing.py#L75-L86): the fold. Every state change in the system is one of these branches.
- [`Account.load`](event_sourcing.py#L88-L101): replay from the start or from a snapshot, optionally stopping at a version.
- [`Account.withdraw`](event_sourcing.py#L103-L109): a command. It checks the rules against the loaded state, then appends with `expected_version=self.version`, so it fails if anyone else got there first.
- `Event` is a frozen dataclass: trying to change one raises an error, and a test checks it.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: an in-memory event store, with the "two servers" as two objects in one process. Real output:

![Animated recording of python demo.py](../assets/demos/14-event-sourcing.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: an in-memory event store; two 'servers' are two objects in one process

[1/4] The stored events, and the state they add up to
      v1  Opened        0
      v2  Deposited   100
      v3  Withdrew     30
      v4  Deposited    50
      v5  Withdrew     50
      replayed -> balance 70 at version 5

[2/4] Time travel: the balance as of version 4 was 120. A normal table
      that stores only the latest balance can't answer that.

[3/4] Two servers both read version 5 (balance 70) and both try to withdraw 60
      no version check        A ok, B ok -> balance -50
      expected_version check  A ok, B refused on retry (balance 10) -> balance 10

[4/4] An account with 10,437 events. Rebuilding its state:
      from the first event:     replayed 10,437 events -> balance 10,436
      from the latest snapshot: replayed 437 events -> balance 10,436

RESULT: the balance was always derived from events, so history and time travel came
        free. Without a version check two withdrawals overdrew the account; with one,
        the second was re-decided and refused. Snapshots cut a rebuild from
        10,437 events to 437.
```
<!-- demo-output:end -->

The race in part 3 is the one to remember. Without the version check, both withdrawals of 60 succeeded against a balance of 70, leaving -50. Each server made a correct decision *based on what it read*; they just read the same thing. With the check, server B's append was refused. It re-read the stream, saw a balance of 10, and refused the withdrawal itself.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`WITHDRAW = 30`**: both servers now try to take out 30 instead of 60, from a balance of 70. Does the version check still matter?
   <details><summary>Answer</summary>

   <!-- predict: WITHDRAW = 60 => WITHDRAW = 30 -->
   ```text
   no version check        A ok, B ok -> balance 10
   expected_version check  A ok, B ok after retry -> balance 10
   ```
   Both runs end at 10, the right answer, because 30 + 30 fits in 70. The check still fired: B's append was refused, B re-read the account at its new version and decided again. That is the point of optimistic concurrency: it doesn't block anyone, it only forces a decision to be made on the latest state. Here the re-decision agreed with the first one; at 60 it didn't.
   </details>

2. **`SNAPSHOT_EVERY = 10_436, 100`**: a snapshot every 100 events instead of every 1,000. How many events does the fast rebuild replay?
   <details><summary>Answer</summary>

   <!-- predict: SNAPSHOT_EVERY = 10_436, 1000 => SNAPSHOT_EVERY = 10_436, 100 -->
   ```text
   from the latest snapshot: replayed 37 events -> balance 10,436
   ```
   37 instead of 437: a rebuild replays at most one interval of events. The cost moves to writes: 104 snapshots saved instead of 10. Production systems pick the interval from how slow a rebuild may be, not from a rule of thumb.
   </details>

## Trade-offs

| | Event sourcing | State in a table (CRUD) |
|---|---|---|
| History and audit | Built in, complete | Extra work, can drift from the data |
| "What was it on March 3rd?" | Replay to that point | Only if you stored it separately |
| Reads | Need projections or replay | Direct |
| Changing your data model | Events are forever: old shapes must stay readable | Migrate the table |
| Complexity | High | Low |

- **Events are forever.** You'll want to rename fields and split events, but years of old events still have the old shape. Every reader must understand every past version (often by "upcasting" old events to the new shape as they're read).
- **Projections lag.** They're usually updated asynchronously, so a user who just made a deposit may not see it in a projection yet. Read from the stream itself when that matters.
- **The consistency boundary is the stream.** The version check protects one stream. A rule spanning two accounts ("transfer must debit and credit together") needs a different design, such as a saga or a single stream for the transfer.
- **Deleting personal data is hard** when events are immutable. A common approach is to encrypt each person's data with their own key and delete the key when asked.
- **It's not for everything.** For a settings page or a to-do list, a table is simpler and fine. Event sourcing pays off where history, audit and "how did we get here?" are core to the domain: ledgers, orders, inventory.

## How it's done in production

- **Martin Fowler's "Event Sourcing"** (2005) is the classic description of the pattern: "Capture all changes to an application state as a sequence of events."
- **Microsoft's Azure Architecture Center** documents the pattern for cloud systems. It describes storing "the full series of actions taken on an object in an append-only store", building materialized views "because it's costly to read and replay events", and creating snapshots "at specific intervals, such as every N events". It lists eventual consistency and event versioning among the main issues to plan for, the same two trade-offs above.

## Interview angle

1. "What is event sourcing, and why would you use it?" Store state changes as immutable events and derive state by replaying them. Use it for a complete audit trail, time travel, and rebuilding views. *Likely follow-up:* what does it cost? Read complexity, event versioning, and eventual consistency of projections.
2. "Two requests withdraw from the same account at once. How do you prevent overdraft?" Optimistic concurrency: append with the expected version, have the store reject a stale one, and let the loser re-read and re-decide. *Likely follow-up:* why not lock the account instead? A lock makes every request wait while one decides. Optimistic concurrency lets them all proceed and retries only the rare loser, which suits aggregates like one account that rarely see two writers at once.
3. "Replaying a million events per request is slow. Fix it." Snapshots every N events, plus projections for read-heavy queries. Both are rebuildable caches. *Likely follow-up:* how do you pick N? Measure the replay time per event, and choose N so the worst-case replay stays inside your latency budget.
4. "You find a bug in how a projection calculated monthly totals. What do you do?" Fix the projection code, build a new projection by replaying all events, and switch reads over. The events themselves were never wrong. *Likely follow-up:* how do you switch reads without downtime? Build the new projection next to the old one, let it catch up to the live position, then move reads over and delete the old one.
5. "How do you change the structure of an event that's been stored for three years?" Never edit stored events. Add a new event version, and either teach readers both shapes or upcast old events as they're read. *Likely follow-up:* what's upcasting? Converting an old event into the new shape as it's read, so the rest of the code only ever sees the newest version.
6. "Event sourcing vs. a change-data-capture stream from a normal database?" CDC streams row changes after the fact (what changed). Event sourcing records domain events as the source of truth (why it changed: `Withdrew` versus a balance column decreasing). *Likely follow-up:* can they work together? Yes: CDC is a way to get events out of an existing database without rewriting it. You just get row changes, not the reasons for them.
7. "A user asks you to delete their data, but your events are immutable. What do you do?" Keep personal data out of events where possible. Otherwise encrypt it per user and delete the key (crypto-shredding), or keep personal data in a separate deletable store referenced by ID. *Likely follow-up:* what about backups? They hold the same personal data. Crypto-shredding covers them too: once the key is deleted, the copies in old backups can't be read.
8. "How do projections stay in sync with the event store?" Each projection tracks the position of the last event it processed and polls or subscribes for newer ones, so it's eventually consistent. Make projection updates idempotent, since an event may be delivered twice (chapter 06). *Likely follow-up:* how does a user see their own write straight away? Read their own aggregate from the event stream, or wait until the projection has reached their write's position before answering.

## Red flags

What makes an interviewer mark you down on this topic:

- Editing or deleting stored events to fix mistakes.
- No concurrency check, so two decisions are made on the same version.
- Replaying every event on every request, with no snapshots or projections.
- No plan for changing an event's shape years later.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **A projection across accounts:** keep a balance per account, safely re-runnable. *Hint:* remember the last version read per stream and use `read(stream, after_version=...)`.
2. **Upcasting an old event name:** read years-old `Debit` events as `Withdrew`. *Hint:* stored events never change; only `apply` needs to understand both names.

## Go further

- Martin Fowler, [Event Sourcing](https://martinfowler.com/eaaDev/EventSourcing.html) (2005).
- Microsoft, [Event Sourcing pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/event-sourcing): append-only stores, materialized views, snapshots, and the issues to plan for.
- Chapter [11 · Write-Ahead Log](../11-write-ahead-log/): the same "append, then replay" idea one level down, inside a database.
