# Mock Interview 9 · Design a Coordination Service

> "Design a small, highly reliable service that stores configuration, leader leases and service membership for the rest of our infrastructure."

## 1. Clarify (5 min)

- **What's stored?** *Small values: config, locks, leader leases, service addresses. Kilobytes each, gigabytes total at most.*
- **Guarantee?** *Strong consistency: every client must see the same, latest value. A wrong answer is worse than no answer.*
- **Availability?** *Must survive any single machine failure, and ideally two.*
- **Read/write mix?** *Reads dominate; writes are maybe hundreds per second.*

## 2. Estimate (5 min)

- **Data:** tiny. It fits in memory on every node.
- **Writes:** about 100 per second, each needing a majority round trip.
- **Cluster size:** **5 nodes** tolerate 2 failures (a majority is 3). 3 nodes tolerate only 1. 4 nodes still tolerate only 1, so use odd sizes.

## 3. API and data (5 min)

- `get(key)`, `put(key, value, expected_version)`, `watch(key)`
- `acquire_lease(name, ttl) -> (lease, fencing_token)`, `renew`, `release`
- Each node: a replicated log of commands, applied in order to an in-memory map.

## 4. High-level design (10 min)

```
clients --> leader (writes and linearizable reads) --replicates log--> 4 followers
each node: Raft log --> state machine (key-value map + leases), snapshots for compaction
```

## 5. Deep dives (15 min)

**Agreeing on every write.** ([chapter 18](../18-raft-consensus/))
Use Raft: the leader appends each write to its log, replicates it, and commits once a majority stores it. The critical safety rule is that nodes vote only for candidates whose log is at least as up to date as theirs. In chapter 18's chaos test, 200 randomized crash-and-partition runs produced 0 safety violations with that rule and 143 without it.

**Leader election.** ([chapter 10](../10-leader-election/))
Randomized election timeouts prevent split votes: with identical timeouts, 100 of 100 elections deadlocked in chapter 10's simulation. A partitioned old leader may still *believe* it leads, but it can't commit anything without a majority.

**Leases and locks.** ([chapter 09](../09-distributed-lock/))
Leases are commands in the log, so every node agrees on who holds what. Return a fencing token with each lease (the log index works well), so services protected by the lock can reject a paused old holder.

**Log growth.** ([chapter 11](../11-write-ahead-log/))
The log grows forever. Snapshot the state machine periodically and truncate the log, exactly like a write-ahead log checkpoint.

## 6. Follow-ups you'll get

1. **"How do you serve reads without going through the log?"** The leader confirms it still has a majority (a heartbeat round) before answering, or clients accept possibly stale reads from followers.
2. **"How do clients find out a value changed?"** Watches: the client registers interest, and the service notifies it after the change commits.
3. **"Why not put all our data here?"** Every write costs a majority round trip through one leader. It's built for small, critical data.
4. **"Spread across 3 regions?"** Place nodes 2 + 2 + 1, so losing any one region still leaves a majority. Write latency becomes cross-region.

5. **"Why not a primary with asynchronous replicas? It's faster."** Because a failover can lose writes the client was told succeeded ([chapter 19](../19-database-replication/)): in the chapter 19 demo, async lost 3 acknowledged writes when the primary crashed. For locks and configuration, a lost write means two holders of the same lock. A majority commit never acknowledges a write a failover can lose.

## 7. Red flags interviewers notice

- Even cluster sizes, or no reasoning about the majority.
- Leader election without terms, or without explaining split brain.
- Leases with no fencing tokens.
- No log compaction, so recovery time grows forever.
