# 28 · Transactions and isolation

> Two people buy the last seat at the same moment. See which isolation levels sell it twice, and what it costs to stop that.

![One seat left and two buyers. Both transactions count 9 of 10 seats taken, so both book. Under snapshot isolation both commit and 11 of 10 seats are sold. Under serializable the second is refused, runs again, counts 10 and is told no. Below, wrong results out of 86 orders: read uncommitted 46, read committed 57, snapshot 36, serializable 0](../assets/28-transactions-and-isolation.svg)

## The problem

A flight has 10 seats and 9 are sold. Your booking code is careful: count the seats taken, and book only if there's room. It passes every test. Then Ada and Ben press "Book" in the same instant. Both requests count 9, both see room, and both get a confirmation. You've sold 11 seats on a plane that has 10.

You did use a transaction. It didn't help, because a transaction protects you only as far as its **isolation level** says, and the usual default allows this. The bug never appears when you test alone, and it's hard to reproduce, because it depends on timing.

This chapter removes the luck. It runs two transactions in **every order their steps can mix in**, at four isolation levels, and counts how many end wrong.

## How it works

A **transaction** is a group of reads and writes that the database treats as one unit. It ends in a **commit** (all of it is saved) or a **rollback** (none of it is). The usual summary is **ACID**: *atomic* (all or nothing), *consistent* (your rules still hold afterwards), *isolated* (others running at the same time don't disturb it) and *durable* (once committed, it survives a crash, which is [chapter 11](../11-write-ahead-log/)). The I is the one you can turn up or down.

**What counts as right?** Run the transactions one at a time, in any order, and whatever comes out is fine. That's called **serial** execution. When transactions overlap, the result is right if *some* serial order could have produced it. If none could, something went wrong. The common ways have names:

- **Dirty read:** you read a change that was never committed. Ada's balance shows 1,000,000, and then that change is cancelled.
- **Read skew:** you read two values from two different moments. An audit adds up Ada's account before a transfer and Ben's after it, and finds 30 that don't exist.
- **Lost update:** two transactions read 100, each adds 50, and both write 150. One deposit has vanished.
- **Write skew:** two transactions read the same facts, then write *different* rows. Two doctors each check that the other is on call, and both go home.
- **Phantom:** a row that didn't exist when you searched appears afterwards, and would have changed your decision. That's the seat.

**Each isolation level rules out more of them.** To do that without making readers wait, the database keeps old **versions** of each value, stamped with the commit that wrote them. This is **MVCC** (multi-version concurrency control). The levels differ in which version a read returns, and in what is checked at commit:

| Level | A read returns | Checked at commit |
|---|---|---|
| Read uncommitted | The latest write, committed or not | Nothing |
| Read committed | The latest committed version, at each read | Nothing |
| Snapshot | The version from when the transaction began | Did anyone else change a row I **wrote**? |
| Serializable | The version from when the transaction began | Did anyone else change a row I wrote **or read**, or add one my search would have found? |

When a check fails, the database refuses the commit with a **conflict**. Nothing is saved, and your program runs the transaction again from the beginning, with fresh reads.

The last two rows explain the seat. Ada and Ben wrote different rows, so snapshot isolation sees no clash. But Ben's decision rested on the count of 9, which was out of date. Only serializable checks what you read.

## The code

All in [transactions.py](transactions.py). It's longer than most chapters (223 lines), because it holds both the database and the harness that tries every order:

- [`Database`](transactions.py#L48-L76) keeps a list of versions per key. [`Database.read`](transactions.py#L59-L62) finds the newest version at or before a given commit, so reading an old snapshot never blocks anyone.
- [`Transaction.put`](transactions.py#L100-L101) writes to a private buffer. That makes a rollback free: drop the buffer.
- [`Transaction._see`](transactions.py#L103-L111) is where reads differ. Read uncommitted looks in other transactions' buffers ([line 109](transactions.py#L109)). Snapshot and serializable read as of the start ([line 111](transactions.py#L111)).
- [`Transaction._must_refuse`](transactions.py#L123-L136) is the check at commit. A search is remembered as a question, not as a list of rows ([line 95](transactions.py#L95)). That's how it catches a row that didn't exist yet.
- [`run`](transactions.py#L150-L198) steps transactions in an exact order. Each one is a Python generator, and every `yield` marks a moment when the other may run.
- [`count_wrong`](transactions.py#L218-L233) needs no rule per bug. It runs the pair one after the other, both ways round, and calls any other result wrong.

## Run it

```bash
python demo.py
python -m unittest
```

Everything runs in one process, and the demo chooses who goes next, so every run is the same. Real output:

![Animated recording of python demo.py](../assets/demos/28-transactions-and-isolation.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: transactions take turns in one process, in an order the demo chooses

[1/3] 1 seat left of 10. Ada and Ben book at the same time
      snapshot
        ada counts 9 of 10 seats taken
        ben counts 9 of 10 seats taken
        told 'you're booked': Ada and Ben. Seats sold: 11 of 10
      serializable
        ada counts 9 of 10 seats taken
        ben counts 9 of 10 seats taken
        ben counts 10 of 10 seats taken
        told 'you're booked': Ada. Seats sold: 10 of 10

[2/3] Two transactions, every order their steps can mix in: how many end wrong?
                                   read          read
                   orders   uncommitted     committed      snapshot  serializable
      dirty read        6             2             0             0             0
      read skew        20             6             3             0             0
      lost update      20            14            18             0             0
      write skew       20            12            18            18             0
      phantom          20            12            18            18             0

[3/3] 5,000 payments by 500 customers, 20 at a time
                          overdrawn   money missing   retries
      read uncommitted            2           1,108         0
      read committed              2           1,337         0
      snapshot                    2               0        31
      serializable                0               0        81

RESULT: of 86 orders, read committed (the default in PostgreSQL and Oracle)
        got 57 wrong and snapshot 36. Serializable got 0 wrong, and paid for it by
        running 81 of 5,000 payments again.
```
<!-- demo-output:end -->

What to notice:

- **Part 1: snapshot isolation sold 11 of 10 seats, with no error anywhere.** Serializable let both count 9, then refused Ben's commit. On the second run Ben counted 10 and was told no, which is the right answer.
- **Part 2, lost update: 18 of 20 orders went wrong at read committed.** The 2 that worked are the orders where one finished before the other began. So this isn't a rare unlucky timing. If two such transactions overlap at all, you lose a deposit.
- **Stronger isn't always "fewer bugs" between the two weakest levels.** Read uncommitted lost fewer updates than read committed, 14 against 18, because it sometimes saw the other's write early. That's luck, not protection: it's also the only level with dirty reads.
- **Snapshot fixes the first three bugs and none of the last two.** Write skew and phantoms still went wrong in 18 of 20 orders.
- **Part 3: the bugs are rare in real traffic, which is what makes them dangerous.** At read committed, 5,000 payments overdrew only 2 customers, but 1,337 was paid out and never taken from any account. Serializable made no mistakes and ran 81 payments again, about 1.6%.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`AT_ONCE = 200`**: ten times more payments running at the same time. What happens to the mistakes, and to the retries?
   <details><summary>Answer</summary>

   <!-- predict: AT_ONCE = 20  => AT_ONCE = 200  -->
   ```text
   read uncommitted           16          15,143         0
   read committed             21          19,005         0
   snapshot                   28               0       331
   serializable                0               0       633
   ```
   Both grow. Read committed now loses 19,005, about 14 times as much. Serializable is still always right, but reruns 633 payments, 13% of them. That's its real price: the more transactions want the same rows at once, the more work is done twice.
   </details>

2. **`OPENING = 10_000`**: give customers so much money that nobody can run out. Which bugs disappear?
   <details><summary>Answer</summary>

   <!-- predict: OPENING = 250  => OPENING = 10_000  -->
   ```text
   read uncommitted            0           1,508         0
   read committed              0           1,737         0
   snapshot                    0               0        37
   serializable                0               0       100
   ```
   Nobody is overdrawn, so at snapshot everything looks perfect. The write skew is still there, but it only shows when a customer is near zero. Test data is often like this: plenty of money, plenty of seats. The lost updates don't care about balances, so read committed still loses 1,737.
   </details>

3. **`SEATS = 11`**: now there's room for both Ada and Ben. Does serializable still make Ben try again?
   <details><summary>Answer</summary>

   <!-- predict: SEATS = 10 => SEATS = 11 -->
   ```text
   ben counts 9 of 11 seats taken
   ben counts 10 of 11 seats taken
   told 'you're booked': Ada and Ben. Seats sold: 11 of 11
   phantom          20             0             0             0             0
   ```
   Yes. Ben counts twice, although both bookings were fine all along. The database knows only that something Ben read has changed, not whether it matters to your rule. A refused commit means "this might be wrong", so some retries are unnecessary. That's the safe way round.
   </details>

## Trade-offs

| | Read committed | Snapshot | Serializable |
|---|---|---|---|
| **Dirty reads, read skew** | Stops dirty reads only | Stops both | Stops both |
| **Lost updates** | Allowed, unless you lock or update in one statement | Refused | Refused |
| **Write skew, phantoms** | Allowed | Allowed | Refused |
| **Your code must retry** | Not for conflicts | Yes | Yes, more often |
| **Good fit** | Simple changes to one row | Reports and long reads | Rules that span several rows: seats, stock, shifts, limits |

You don't always need the strongest level. These fix one bug at a time:

- **Let the database do the arithmetic.** `UPDATE accounts SET balance = balance + 50` reads and writes in one step, so there's no gap for a lost update.
- **Lock what you read.** `SELECT ... FOR UPDATE` makes other writers of those rows wait (challenge 1 builds a version of it). It can't lock a row that doesn't exist yet, so it doesn't stop a phantom by itself.
- **Add a constraint.** A unique index on `(flight, seat_number)` makes it impossible to sell one seat twice, whatever the isolation level. For rules a constraint can express, it's the simplest fix and the hardest to get wrong.

**What this chapter leaves out:** waiting for locks and the **deadlocks** that come with it (two transactions each waiting for the other), saving commits to disk ([chapter 11](../11-write-ahead-log/)), and transactions that span several machines. When one step is an outside call, such as charging a card, no isolation level covers it: you need [idempotency keys](../13-idempotency-and-retries/).

## How it's done in production

- **PostgreSQL** uses read committed by default. Its "repeatable read" is snapshot isolation, and the docs warn that rules enforced at that level "are not likely to work correctly without careful use of explicit locks". Ask for read uncommitted and you get read committed. Unlike this chapter's check at commit, a second writer of the same row waits for the first. At repeatable read and above, it then fails with `could not serialize access due to concurrent update` if the first one committed.
- **PostgreSQL's serializable** adds predicate locking: it records what each transaction read, including searches, without blocking anyone, and cancels one when a dangerous pattern appears. The docs say applications "must be prepared to retry".
- **Oracle** offers read committed (the default) and a level named serializable. The ACIDRain paper below lists that level as snapshot isolation. Check what a level does, not what it's called.
- **FoundationDB** works much like this chapter: multi-version reads, no blocking, and conflicting transactions "will fail at commit time and will usually be retried by the client". It doesn't support transactions lasting over five seconds.
- **CockroachDB** makes serializable the default, and its docs demonstrate why with the two doctors. **SQLite** gets there by allowing one writer at a time.
- **This gets exploited.** In the 2017 **ACIDRain** paper, two Stanford researchers examined 12 popular online shop applications and verified 22 attacks that corrupt stock, overspend gift cards or steal goods by sending requests at the same moment. 17 of the 22 would work even at serializable, because the code hadn't put the whole check-then-act inside one transaction.

## Interview angle

1. "Two users book the last seat at the same time. How do you prevent a double booking?" Name the race first: both check, then both write. Then fix it with a unique constraint on the seat, a locked row for the flight, or serializable with retries. *Likely follow-up:* which would you pick? The constraint if seats are numbered: it needs no retry loop and can't be forgotten by the next developer.
2. "What does each letter of ACID mean?" Atomic, consistent, isolated, durable. Say that isolation is adjustable and that the default usually isn't the strongest. *Likely follow-up:* which one does a write-ahead log give you? Durability, and atomicity after a crash.
3. "What's the difference between read committed and repeatable read?" At read committed every statement sees the newest committed data, so two reads can disagree. At repeatable read (snapshot, in PostgreSQL) the whole transaction sees one moment. *Likely follow-up:* is snapshot enough for a transfer? Yes for two transfers out of one account: both write that row, so one is refused. It's rules across *different* rows that break.
4. "What is write skew?" Two transactions read the same data and write different rows, each fine alone and wrong together. Here it went wrong in 18 of 20 orders at snapshot, and 0 at serializable. *Likely follow-up:* fix it without serializable? Lock the rows you based the decision on.
5. "Why not use serializable everywhere?" You pay in retries when many transactions want the same rows: 81 of 5,000 with 20 at once, 633 with 200. *Likely follow-up:* how do you keep that low? Short transactions, fewer hot rows, and no waiting for a user or an API in the middle.
6. "Your code gets a serialization failure. What now?" Run the whole transaction again, including its reads and decisions, with a limit and a short random delay. *Likely follow-up:* why not retry just the commit? The decision was made from old data, so it may no longer be allowed.
7. "How does a database let people read while others write?" It keeps several versions of each row, and each transaction reads the one that fits its snapshot. *Likely follow-up:* what's the cost? Old versions pile up and must be cleaned (`VACUUM` in PostgreSQL), and one long transaction holds all of that back.
8. "You added transactions and still have a race. Why?" Often the read happened before the transaction began, or in an earlier request, so the database never knew the write depended on it. The isolation level can be too weak too. *Likely follow-up:* what if a user edits a form for ten minutes? Keep a version number on the row and refuse the save if it changed, as [chapter 14](../14-event-sourcing/) does.

## Red flags

- **"I'd wrap it in a transaction"** with nothing about the isolation level. At the usual default, the seat is still sold twice.
- **Reading a balance into your code, changing it and writing it back** at read committed. 18 of 20 orders lost a deposit.
- **Choosing serializable without a retry loop.** Users see errors for requests that would have worked a moment later.
- **Calling a payment provider inside a transaction.** It holds the transaction open for as long as the provider takes, and a rollback can't undo the charge.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Protect one read:** add `Transaction.get_for_update(key)`, so that at snapshot level a commit is refused if that key changed, even though you never wrote it. It's enough to keep one doctor on call. *Hint:* remember the keys it was used on, and look at them in `_must_refuse` before the early return for levels below serializable.
2. **Throw away old versions:** add `Database.vacuum()`, which removes versions nobody can read any more. *Hint:* for each running transaction, find the one version it would read for a key. Keep those and the newest, and drop the rest.

## Go further

- PostgreSQL 18, [Transaction Isolation](https://www.postgresql.org/docs/18/transaction-iso.html): every level, with examples, and [Routine Vacuuming](https://www.postgresql.org/docs/18/routine-vacuuming.html) on cleaning up old versions. The [SSI wiki page](https://wiki.postgresql.org/wiki/SSI) collects write skew examples you can paste into two terminals.
- Berenson and others, [A Critique of ANSI SQL Isolation Levels](https://arxiv.org/abs/cs/0701157), 1995: the paper that defined snapshot isolation.
- Ports and Grittner, [Serializable Snapshot Isolation in PostgreSQL](https://arxiv.org/abs/1208.4179), 2012.
- Warszawski and Bailis, [ACIDRain: Concurrency-Related Attacks on Database-Backed Web Applications](http://www.bailis.org/papers/acidrain-sigmod2017.pdf), 2017.
- FoundationDB, [Developer Guide](https://apple.github.io/foundationdb/developer-guide.html): the same optimistic check, in production.
- Oracle, [Data Concurrency and Consistency](https://docs.oracle.com/en/database/oracle/oracle-database/19/cncpt/data-concurrency-and-consistency.html). CockroachDB, [Serializable Transactions](https://www.cockroachlabs.com/docs/stable/demo-serializable). SQLite, [Isolation In SQLite](https://www.sqlite.org/isolation.html).
