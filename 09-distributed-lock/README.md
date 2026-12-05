# 09 · Distributed Lock

> Let only one machine do something at a time, and survive the machine that *thinks* it still holds the lock.

![A GC pause, an expired lease and a rejected stale write](../assets/09-distributed-lock.svg)

## The problem

Three copies of your billing service run behind a load balancer. At midnight each one wakes up to "generate this month's invoices". You need exactly one to do it, or customers get billed three times. Inside one program you'd use a mutex. Across machines you need a **distributed lock**: a shared service that grants permission to one client at a time.

The hard part isn't granting the lock. It's what happens when the holder crashes, or worse, *stops for a while and then carries on*.

## How it works

**Leases instead of locks.** If a client crashes while holding a plain lock, nobody can ever take it again. So the lock is a **lease**: it expires on its own after a **TTL** (time to live) unless the holder renews it. A crashed holder's lease simply runs out.

**Bug 1: releasing a lock you no longer hold.** Client A's lease expires because it was slow, and client B acquires the lock. Then A finishes and "releases" it with a plain delete. That deletes *B's* lock, so client C can walk in while B is still working. The fix is to release only if the lock is still *yours*: compare, then delete.

**Bug 2: the zombie writer.** A acquires the lease, then freezes. Long garbage-collection pauses, a stalled VM and an overloaded host all do this, and A can't notice, because it isn't running. Its lease expires and B acquires the lock and writes. Then A wakes up and, from its own point of view, it still holds the lock, so it writes too. *No check A could make beforehand prevents this*: A could check its lease, then pause right after the check.

The fix has to live in the **resource**, not the client. Every lease comes with a **fencing token**, a number that goes up by one on every acquire. Clients send their token with every write, and the storage remembers the highest token it has seen and **rejects anything lower**. A's token (1) is older than B's (2), so A's late write is refused.

## The code

All in [distributed_lock.py](distributed_lock.py):

- [`_current`](distributed_lock.py#L47-L52): an expired lease counts as not held, checked on every access.
- [`acquire`](distributed_lock.py#L54-L63): grants a lease with the next token. [Line 45](distributed_lock.py#L45): the counter is never reset or reused, even across expiries and different lock names, so a newer lease always has a bigger token.
- [`renew`](distributed_lock.py#L65-L74) and [`release`](distributed_lock.py#L76-L82) both check that the lease's token is still the current one. Like `acquire`, `renew` rejects a zero or negative TTL with `ValueError`, leaving the existing lease unchanged.
- [`release_unchecked`](distributed_lock.py#L84-L90): bug 1, kept on purpose so the demo and a test can show it.
- [`FencedStorage.write`](distributed_lock.py#L105-L112): the half of the fix that lives in the resource.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: one in-memory lock service and in-memory storage, with a clock moved by hand. A "GC pause" is the clock jumping forward while the client does nothing. Real output:

![Animated recording of python demo.py](../assets/demos/09-distributed-lock.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: one lock service, lease TTL 10 s, simulated clock

[1/3] Leases
      t=0:  A acquires 'job' -> token 1; B tries -> refused
      t=10: A never renewed, the lease expired; B tries again -> token 2

[2/3] A's lease expired and B took the lock. Then A 'releases' it.
      DEL without checking the owner   -> working at once: B, C
      release only if token matches    -> working at once: B

[3/3] A pauses for 15 s while holding the lock (TTL 10 s). B tries to take it and write.
      A wakes up and writes too:
      storage ignores tokens   B's write ok, A's write ok -> file says 'written by A (stale)'
      storage checks tokens    B's write ok, A's write rejected -> file says 'written by B'

RESULT: a lease alone did not stop two clients writing. Without fencing, the file
        ended up 'written by A (stale)'. With fencing tokens the stale
        write was rejected and the file says 'written by B'.
```
<!-- demo-output:end -->

Part 2 shows bug 1: with a plain delete, B and C end up working at the same time. Part 3 shows bug 2: without fencing, A's stale data overwrites B's, even though the lock service behaved perfectly the whole time.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`PAUSE = 5.0`**: A's pause is now shorter than its 10-second lease. Does anything go wrong, with or without fencing tokens?
   <details><summary>Answer</summary>

   <!-- predict: PAUSE = 15.0  # => PAUSE = 5.0  # -->
   ```text
   storage ignores tokens   B never got the lock, A's write ok -> file says 'written by A'
   RESULT: the pause ended before the lease did, so B never got the lock and only A
   ```
   Nothing goes wrong: A wakes up with its lease still valid, so B was refused and there's only one writer. That's why the lease-only design passes every test: in testing, pauses are short. The bug needs a pause longer than the lease, and garbage-collection pauses, VM migrations and swapping have no upper bound. A longer lease only makes the bug rarer. Fencing tokens make it impossible.
   </details>

## Trade-offs

| | Lease only | Lease + fencing tokens | Lease + idempotent work |
|---|---|---|---|
| Stops crashed holders blocking forever | Yes | Yes | Yes |
| Safe against a paused holder | No | Yes | Yes |
| Needs the resource's cooperation | No | Yes: it must check tokens | Yes: it must detect repeats |
| Good for | Avoiding duplicate *effort* | Protecting *correctness* | Protecting correctness |

- **Ask what the lock is for.** If it only stops two machines doing the same work (efficiency), an occasional double run costs a little CPU and a lease is enough. If two holders would corrupt data or charge twice (correctness), you need fencing or idempotent operations.
- **Fencing needs the resource's help.** A database can do it with a conditional write, such as `UPDATE ... WHERE last_token < :token`. If the resource can't check tokens, make the operation itself idempotent (chapter 13), or use the resource's own compare-and-set.
- **The lock service must not be a single point of failure.** One Redis or one process holding all leases is down when it's down, and loses leases when it restarts. Production lock services replicate their state with a consensus protocol, so a majority of nodes must agree before a lease is granted (chapters 10 and 18).
- **TTL tuning.** A short TTL frees a crashed holder quickly, but a healthy holder must renew often and loses the lease on a hiccup. A long TTL is calmer but leaves the job stuck for longer after a crash. Renew at around a third of the TTL.
- **What this chapter leaves out:** replication of the lock service, waiting queues (blocking until the lock frees up instead of retrying), and read/write locks.

## How it's done in production

- **Redis** `SET` supports `NX` ("only set the key if it does not already exist") and `PX` ("set the specified expire time, in milliseconds"). Together they make a single-instance lease. The Redis docs mark the simple `SET`-based locking pattern as "discouraged in favor of the Redlock algorithm", their multi-instance design, so read their distributed-locks guidance before relying on either.
- **Martin Kleppmann's "How to do distributed locking"** (2016) is the source of the zombie-writer example in this chapter. A client holding a lock is paused for longer than its lease; meanwhile another client acquires it. His fix is the fencing token: a number that increases with every lock grant, checked by the storage server, which remembers that it has already processed a write with a higher token and rejects the older one.

## Interview angle

1. "Design a lock so only one instance runs the nightly job." A lease from a lock service, with a TTL and renewal, plus a compare-and-delete release. *Likely follow-up:* what if the holder pauses past its TTL? Explain the zombie writer and fencing tokens.
2. "Why can't the client just check that it still holds the lock before writing?" Because it can pause *after* the check and before the write. The check and the write aren't atomic, and the client can't observe its own pause. *Likely follow-up:* then what does make it safe? A fencing token that the storage itself checks on every write, so a stale holder's write is refused however long it paused.
3. "Implement release safely in Redis." Store a unique value (such as a random ID or the token) when you acquire. Release with a Lua script that deletes the key only if the value still matches, so the compare and the delete happen atomically. *Likely follow-up:* why not GET the value, compare it in the client, then DEL? Between those commands the lease can expire and another client can acquire it, and your DEL would release their lock.
4. "What TTL would you pick?" Long enough that a healthy holder renews comfortably (renew at about a third of the TTL), short enough that a crash doesn't stall work for too long. Then add fencing, because no TTL is safe against an unbounded pause. *Likely follow-up:* what happens if renewal fails? The holder must assume it has lost the lock and stop before the TTL runs out, since it can't know what the lock service has done since.
5. "How does the storage check fencing tokens if it's a SQL database?" Keep `last_token` on the row (or in a side table) and write with `UPDATE ... SET value = :v, last_token = :t WHERE id = :id AND last_token <= :t`. Zero rows updated means a newer holder has already written. *Likely follow-up:* why `<=` rather than `<`? So the current holder can write more than once with its own token. Only a strictly older token is refused.
6. "Single Redis node as the lock service: what can go wrong?" If the node restarts without persistence, every lease is forgotten and two clients can hold the same lock. With asynchronous replication, a failover can promote a replica that never received the latest lease. For correctness, use a consensus-backed store, with fencing either way. *Likely follow-up:* what about Redlock, which spreads the lock over several Redis nodes? Martin Kleppmann's article in Go further argues that it depends on timing assumptions and still needs fencing. Know that the debate exists, and lead with fencing either way.
7. "Is a distributed lock the right tool at all?" Often not. If the work can be made idempotent, or partitioned so each item has exactly one owner (chapter 03), you avoid lock-service failures and contention entirely. Locks are for genuinely exclusive operations. *Likely follow-up:* give an example where partitioning beats a lock. Instead of locking each account before processing it, route all of an account's work to one worker by hashing its ID, so only one worker ever touches it.
8. "Two services each lock resources X and Y, in opposite orders. What happens?" A distributed deadlock, until a lease expires. Leases bound how long it lasts, but you still lose throughput. Always acquire multiple locks in a global order, or avoid holding more than one. *Likely follow-up:* how would you notice it? Lock waits that end exactly at the lease length, and work that stalls for one TTL and then carries on.

## Red flags

What makes an interviewer mark you down on this topic:

- A lock with no expiry, so a crashed holder blocks everyone forever.
- Releasing with a plain delete that can remove someone else's lock.
- Assuming the holder can check its own lease is still valid before writing.
- A single lock server with no replication, used for correctness.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Re-entrant acquire:** let the current holder extend its own lease. *Hint:* in `acquire`, if the current lease's owner is the caller, return a new `Lease` with the same token.
2. **List active leases:** show who holds what right now. *Hint:* `_current(name)` already filters out expired leases.

## Go further

- Martin Kleppmann, [How to do distributed locking](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html) (2016): GC pauses, expired leases and fencing tokens.
- Redis, [SET command](https://redis.io/docs/latest/commands/set/): `NX`, `PX`, and the note pointing to Redlock.
