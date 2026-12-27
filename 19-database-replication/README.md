# 19 · Database Replication

> Copy every write to other machines for reads and failover, and know exactly what each copy costs you in latency, staleness and lost writes.

![Replica lag and the async / semi-sync / sync trade-off](../assets/19-database-replication.svg)

## The problem

One database server handles your writes and reads. Two things worry you. Reads are growing faster than one machine can serve. And if that machine dies, its last few seconds of data might die with it.

The standard answer is **replication**: one **primary** (or leader) takes every write and streams the changes, in order, to one or more **replicas** (followers). Replicas serve reads, and if the primary dies, one replica is **promoted** to take its place.

That sounds simple, but every replica is a little behind the primary, and *how* far behind decides three things: whether users see their own changes, how long writes take, and which writes vanish in a failover.

## How it works

**The log.** Every write gets a position in the primary's log, its **LSN** (log sequence number): 1, 2, 3, ... Replicas receive entries strictly in that order. How far a replica is behind is its **replication lag**.

**When do you tell the client "saved"?** That's the central choice:

- **Async:** acknowledge immediately, and let replicas catch up whenever. Writes are fast, but if the primary dies, writes it confirmed but hadn't sent yet are **lost**.
- **Semi-sync:** wait until **at least one** replica has received the write. Writes wait for the *fastest* replica, and a confirmed write exists on at least two machines.
- **Sync:** wait until **every** replica has it. Nothing confirmed is ever lost, but every write waits for the *slowest* replica.

**Stale reads.** A user updates their profile, reloads, and the read hits a replica that hasn't received the update yet, so they see their old profile. The fix is **read-your-writes** consistency: after writing, the client keeps the LSN it was given (a **freshness token**). A replica serves the read only if it has reached that LSN; otherwise the read goes to the primary.

**Failover.** When the primary dies, promote the replica that has received the most of the log. Every acknowledged write it doesn't have is gone.

## The code

All in [replication.py](replication.py):

- [`Replica.lsn_at`](replication.py#L46-L49): how much of the log a replica has by a given time. Entries arrive in order ([line 73](replication.py#L73)), so it's a binary search over arrival times.
- [`write`](replication.py#L65-L83): the three modes are three lines, [68](replication.py#L77), [70](replication.py#L79) and [72](replication.py#L81): acknowledge now, at the first arrival, or at the last.
- [`read`](replication.py#L85-L99): with a `min_lsn` token, a lagging replica can't answer, and the read goes to the primary ([line 94](replication.py#L94)).
- [`fail_over`](replication.py#L101-L115): promote the most up-to-date survivor and list the acknowledged writes it doesn't have. `survivors` models losing replicas in the same incident.

## Run it

```bash
python demo.py
python demo.py --seed 7    # a different random run
python -m unittest
```

The demo is a simulation: one primary and two replicas in memory. replica-1 is close (2 to 25 ms away) and replica-2 is far (20 to 300 ms), with delays drawn from a seeded generator. Real output:

![Animated recording of python demo.py](../assets/demos/19-database-replication.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: 1 primary + 2 replicas; a write every 10 ms; network delays are seeded
            replica-1: 2-25 ms away    replica-2: 20-300 ms away

[1/3] Each user updates their profile, then reloads it 50 ms later from a replica
      plain replica reads:        101/200 saw their OLD profile
      with read-your-writes token: 0/200 stale (101 reads sent to the primary instead)

[2/3] How long until the client hears "saved"?
      mode          average       p99
      async           0.0 ms    0.0 ms
      semi-sync      13.0 ms   24.5 ms
      sync          243.3 ms  298.1 ms

[3/3] The primary crashes at t=1000 ms and the most up-to-date replica is promoted
      acknowledged writes lost:
      mode         replicas all fine  replica-1 lost too
      async                        3                  30
      semi-sync                    0                  27
      sync                         0                   0

RESULT: 101 of 200 users saw stale data on a replica; a freshness token fixed all of them.
        Async was fastest but lost 3 confirmed writes; semi-sync lost 0, until the one
        replica that acknowledged them died too: then it lost 27. Sync lost 0.
```
<!-- demo-output:end -->

What to notice:

- **Half the users saw stale data** reading their own profile 50 ms after updating it, almost all of them from the far replica. Lag isn't one number; it depends on which replica you hit.
- **The freshness token fixed every stale read, but not for free:** those 101 reads went to the primary instead. Under real load that's the traffic you added replicas to offload. Challenge 1 makes the replica wait a little instead.
- **The latency ladder is the trade-off:** async 0 ms, semi-sync about 13 ms (the near replica), sync about 243 ms (the far one).
- **Semi-sync's guarantee has a hole.** It lost nothing while the replica that acknowledged the writes survived. When that replica died along with the primary, 27 confirmed writes were gone. Semi-sync means "on at least two machines", not "safe".

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`READ_AFTER_MS = 500`**: users reload their profile half a second after saving instead of 50 ms. How many see old data?
   <details><summary>Answer</summary>

   <!-- predict: READ_AFTER_MS = 50 => READ_AFTER_MS = 500 -->
   ```text
   plain replica reads:        0/200 saw their OLD profile
   RESULT: no user saw stale data: every replica caught up within 500 ms.
   ```
   None, because the slowest replica is at most 300 ms behind. Replication lag is a race between the copy and the next read; give the copy longer than its worst delay and the race disappears. The token still costs nothing here: no read had to go to the primary. Production can't count on a worst case, though: one replica under heavy load can fall minutes behind.
   </details>

2. **`NEAR, FAR = (2, 25), (20, 40)`**: replica-2 moves from another continent (20 to 300 ms) to a nearby data centre (20 to 40 ms).
   <details><summary>Answer</summary>

   <!-- predict: NEAR, FAR = (2, 25), (20, 300) => NEAR, FAR = (2, 25), (20, 40) -->
   ```text
   sync           30.6 ms   39.9 ms
   semi-sync                    0                   1
   ```
   Sync drops from 243 ms to 31 ms on average, because a synchronous write waits for the *slowest* replica. And when replica-1 dies with the primary, semi-sync now loses 1 write instead of 27, because replica-2 is barely behind. Where you put a replica changes both your write latency and how much a double failure costs.
   </details>

## Trade-offs

| | Async | Semi-sync | Sync |
|---|---|---|---|
| Write latency | Local only | The fastest replica | The slowest replica |
| Confirmed writes lost in failover | Possible | Only if the acknowledging replica also dies | Never |
| One slow replica hurts | Nobody | Nobody, unless it's the only one | Every write |
| One replica down | Nothing | Writes stall or fall back to async | Every write stalls |

- **Sync with many replicas is fragile:** one slow or dead replica stalls every write. Real systems usually wait for *some* replicas (a quorum or one named standby), not all.
- **Read scaling and read consistency pull against each other.** Every freshness check that fails sends load back to the primary.
- **Failover is more than promotion:** clients must find the new primary, and the old one must be stopped from accepting writes if it comes back (fencing, chapter 09). Otherwise you get two primaries.
- **What this chapter leaves out:** multi-leader and leaderless (quorum) replication, conflict resolution, and replicas that apply changes later than they receive them.

## How it's done in production

- **PostgreSQL**: "streaming replication is asynchronous by default." Its docs warn that with asynchronous replication, "some transactions that were committed may not have been replicated to the standby server, causing data loss", the 3 lost writes in part 3. The `synchronous_commit` setting chooses how long a commit waits; its valid values are `remote_apply`, `on` (the default), `remote_write`, `local` and `off`.
- **MySQL semisynchronous replication**: the source "waits until at least one replica has received and logged the events" before committing. If a timeout passes with no replica acknowledging, "the source reverts to asynchronous replication." That's Challenge 2, and the reason semi-sync can quietly become async during a slow network.

## Interview angle

1. "How do you scale reads?" Add read replicas. *Likely follow-up:* what about users who need to see their own writes? Freshness tokens (read-your-writes), sticky routing to the primary for a short window, or waiting for the replica to catch up.
2. "Async, semi-sync or sync replication?" Async for latency, accepting a small loss window; semi-sync for a confirmed write on two machines at the cost of one round trip to the nearest replica; sync when no confirmed write may ever be lost, at the slowest replica's speed. *Likely follow-up:* which would you choose for a bank ledger? Synchronous replication to at least one replica, or a consensus-replicated store, since a confirmed payment must never vanish in a failover.
3. "The primary dies. Walk me through failover." Detect it (health checks, chapter 04, or a consensus service), promote the most up-to-date replica, point clients at it, and fence the old primary so it can't accept writes if it returns. *Likely follow-up:* how do you fence the old primary? Give each promotion a higher epoch number and have clients or storage refuse writes from a lower one, or cut the old primary off from the network and storage before promoting.
4. "What's replication lag, and how do you monitor it?" The distance between the primary's latest LSN and the replica's, in entries or seconds. Alert on it, and take a lagging replica out of the read pool. *Likely follow-up:* why might lag jump suddenly? A burst of writes, a long-running query on the replica that holds up replay, or a slow disk or network on that one replica.
5. "Why not make every replica synchronous?" Every write waits for the slowest one, and one dead replica blocks all writes. Use a quorum or a single synchronous standby. *Likely follow-up:* what does a quorum buy you? A write waits for, say, any 2 of 3 replicas, so one slow or dead replica no longer blocks writes.
6. "Semi-sync guarantees no data loss, right?" No. It guarantees a confirmed write reached one replica. If that replica fails with the primary, or semi-sync falls back to async on a timeout, confirmed writes can still be lost. *Likely follow-up:* how would you close that gap? Refuse writes instead of falling back to async, trading availability for durability, or replicate through consensus so every write reaches a majority.
7. "A user posts a comment, refreshes, and it's gone, then it reappears. Why?" Their reads hit different replicas with different lag. Fix it with read-your-writes, or by pinning a session to one replica. *Likely follow-up:* how does read-your-writes work in practice? Remember the LSN of the user's last write and only read from a replica that has replayed at least that far, or read from the primary for a short time after a write.
8. "How do replication and the write-ahead log relate?" Replication usually ships the same log (chapter 11) to replicas, which replay it. The LSN is the shared coordinate. *Likely follow-up:* what's logical replication? Shipping row-level changes instead of the physical log, so a replica can run a different version or keep only some tables.

## Red flags

What makes an interviewer mark you down on this topic:

- Assuming replicas are always up to date.
- Choosing async replication without mentioning the window of lost writes.
- Making every replica synchronous without discussing the slowest-replica problem.
- Failover with no plan to stop the old primary from taking writes again.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Wait instead of redirecting:** let a slightly stale replica wait for its data instead of sending the read to the primary. *Hint:* the replica's `arrivals` list tells you exactly when it will reach `min_lsn`.
2. **Semi-sync that gives up:** fall back to async when no replica acknowledges in time, like MySQL. *Hint:* cap the acknowledgement time at `now_ms + timeout`, count it, then watch failover lose writes again.

## Go further

- PostgreSQL, [Log-Shipping Standby Servers](https://www.postgresql.org/docs/current/warm-standby.html): streaming and synchronous replication.
- PostgreSQL, [`synchronous_commit`](https://www.postgresql.org/docs/current/runtime-config-wal.html#GUC-SYNCHRONOUS-COMMIT).
- MySQL, [Semisynchronous Replication](https://dev.mysql.com/doc/refman/8.4/en/replication-semisync.html).
- Chapter [11 · Write-Ahead Log](../11-write-ahead-log/) and chapter [18 · Raft Consensus](../18-raft-consensus/): the log that replication ships, and the strongly consistent alternative.
