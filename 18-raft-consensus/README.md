# 18 · Raft Consensus

> Make five machines agree on one ordered list of writes, so that a committed write survives any crash or partition that leaves a majority standing.

![Replicated logs, an overwritten uncommitted entry, and the chaos-test result](../assets/18-raft-consensus.svg)

## The problem

Chapter 10 elected a leader. That's the easy half. A key-value store, lock service or config store built on that leader still has to answer harder questions:

- The leader takes a write and crashes. Is the write lost?
- A new leader is elected. Does it have every write the old one confirmed to clients?
- A cut-off old leader keeps accepting writes. What happens to them?

This is **consensus**: getting a group of machines to agree on one sequence of decisions, even when some of them crash or can't talk to each other. It's the foundation of coordination services and many distributed databases.

## How it works

Raft keeps a **replicated log**: every node stores the same list of commands (`set x=1`, `set x=2`, ...) in the same order. Each node applies them, in order, to its own copy of the data. Same commands, same order, same result everywhere.

**Replication.** Clients send writes only to the leader, which appends them to its log and sends them to followers with its heartbeats. Raft calls this message AppendEntries. Each entry remembers the **term** in which the leader received it.

**The consistency check.** With each batch, the leader also sends the index and term of the entry just *before* the new ones. A follower accepts only if it has that same entry. If not, the leader steps back one entry and tries again until they find the point where the logs agree. From there, the leader's log overwrites the follower's. So **if two logs share an entry (same index, same term), they're identical up to that point**.

**Committing.** An entry is **committed** once the leader knows a majority of nodes store it. Only then is it applied and the client told "done". With 5 nodes that's 3 copies, so any 2 can fail.

**The rule that makes it safe.** A node votes for a candidate only if the candidate's log is **at least as up to date** as its own: a later last term wins, and with equal terms the longer log wins. A committed entry is on a majority, and a winner needs votes from a majority. Those two majorities overlap in at least one node, and that node refuses to vote for anyone missing the entry. So **every new leader already has every committed entry**.

**A subtle extra rule.** A leader counts replicas only for entries from *its own* term. An entry from an older term, even one on a majority, could still be overwritten by a future leader (the Raft paper's Figure 8 walks through exactly how), so it becomes committed only indirectly, once a current-term entry after it is committed.

## The code

All in [raft.py](raft.py). It **extends chapter 10's `Cluster` by importing it** ([line 31](raft.py#L31)), so elections, terms, timeouts and partitions are reused, not rewritten.

- [`_up_to_date`](raft.py#L72-L76) and [`_grants_vote`](raft.py#L78-L82): chapter 10's one-vote-per-term rule plus the log check. Chapter 10 runs the election; this chapter overrides only the vote rule and [`_become_leader`](raft.py#L84-L90), which sets up the replication state. `check_log_on_vote=False` turns the check off so the demo can show what breaks.
- [`_send_heartbeats`](raft.py#L94-L102): calls chapter 10's version for terms and timers, then replicates.
- [`_append_entries`](raft.py#L104-L120): the consistency check and back-off, then "the leader's log wins from the agreement point on".
- [`_advance_commit`](raft.py#L122-L133): majority counting, with the current-term rule on [line 127](raft.py#L127).
- [`safety_violations`](raft.py#L141-L145): the property everything protects. Any two nodes must have applied the same command at every position they've both applied.

## Run it

```bash
python demo.py
python demo.py --seed 7    # a different random run
python -m unittest
```

The demo is a simulation: five nodes in one process, a lookup-table network, 10 ms ticks, and seeded random crashes and partitions. Real output:

![Animated recording of python demo.py](../assets/demos/18-raft-consensus.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: 5 nodes in one process, 10 ms ticks, seeded crashes and partitions

[1/4] Leader n4 replicates 3 writes
      logs: n0:x=1,x=2,y=7  n1:x=1,x=2,y=7  n2:x=1,x=2,y=7  n3:x=1,x=2,y=7  n4:x=1,x=2,y=7
      committed on every node: [3] -> every node applied ['set x=1', 'set x=2', 'set y=7']

[2/4] n4 appends 'set z=9' at index 4, then crashes before sending it to anyone
      n3 is elected and commits 'set z=5'. n4 restarts with n4:x=1,x=2,y=7,z=9
      after catching up: n4:x=1,x=2,y=7,z=5
      z=9 was never committed, so no client was ever told it succeeded

[3/4] Partition: old leader n3 + n0 (2 of 5) vs the other 3
      n3 accepted writes at indexes [5, 6] but its commit index stayed at 4: no majority
      the majority elected n4 and committed 'set w=100'.
      After healing, n3 discarded its 2 uncommitted writes;
      every node applied the same 5 commands: True

[4/4] 200 chaos runs: 600 ticks each of random crashes, restarts, partitions and writes
      Unsafe run = two nodes applied different commands at the same log position.
      vote rule                                  unsafe runs
      Raft: candidate's log must be current                0
      ignore the logs when voting                        143

RESULT: committed writes survived a leader crash and a partition. In 200 chaos runs Raft's
        voting rule allowed 0 safety violations; without it, 143 runs ended with nodes
        disagreeing about what had been committed.
```
<!-- demo-output:end -->

What each part shows:

1. **Normal replication.** Three writes reached all five logs and were committed and applied everywhere.
2. **A leader dies holding an uncommitted write.** `z=9` was in one log only, so it was never committed and no client was told it succeeded. The new leader's `z=5` replaced it when the old leader came back.
3. **A partition.** The cut-off leader accepted two writes but could never commit them (2 of 5 isn't a majority). After healing, they were discarded and every node agreed.
4. **The chaos test.** 200 runs of random crashes, restarts, partitions and writes. With Raft's voting rule, no run ever had two nodes apply different commands at the same position. Without it, 143 of 200 did: a node with a stale log won an election and overwrote committed writes.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`RUNS, STEPS = 5, 60`**: a small chaos test, the kind you might write first. Does it catch the broken voting rule?
   <details><summary>Answer</summary>

   <!-- predict: RUNS, STEPS = 200, 600 => RUNS, STEPS = 5, 60 -->
   ```text
   Raft: candidate's log must be current                0
   ignore the logs when voting                          0
   ```
   No. Both rules pass, so this test can't tell a correct implementation from a broken one. The bug needs a particular sequence (a node misses writes, then wins an election) and 5 short runs rarely produce it. A green consensus test proves little unless you've seen it go red against a known bug, which is why this chapter runs the broken rule too.
   </details>

2. **`RUNS, STEPS = 200, 100`**: as many runs, each one sixth as long.
   <details><summary>Answer</summary>

   <!-- predict: RUNS, STEPS = 200, 600 => RUNS, STEPS = 200, 100 -->
   ```text
   ignore the logs when voting                         20
   ```
   20 unsafe runs instead of 143. Longer runs give crashes, restarts and partitions more chances to line up badly. Correct Raft stays at 0 either way: its safety doesn't depend on luck, only the broken rule's failure rate does.
   </details>

## Trade-offs

| | Raft (majority quorum) | Primary + async replica | Single node |
|---|---|---|---|
| Survives | f failures with 2f+1 nodes | The replica, if it was caught up | Nothing |
| Committed write lost on failover | Never | Possible: recent writes may not have reached the replica | Lost with the disk |
| Write latency | One round trip to a majority | Local only | Local only |
| Available during a partition | Majority side only | Depends on failover rules | N/A |

- **Every write costs a majority round trip.** Across regions that's tens of milliseconds per write. Leaders batch and pipeline entries to keep throughput up, but latency is set by the network.
- **Consensus is for decisions, not bulk data.** Use it for metadata, configuration, leases and membership (chapters 09 and 10), and let it point to where bulk data lives.
- **Reads need care too.** A leader that has been partitioned away may serve stale reads. Safe reads go through the log, or confirm leadership with a majority first.
- **What this chapter leaves out:** log compaction and snapshots (chapter 11's checkpoints, applied to the log), membership changes (adding or removing nodes safely), and persistence. Here a "restarted" node keeps its log in memory, standing in for disk.

## How it's done in production

- **The Raft paper** (Ongaro and Ousterhout) is the source of every rule in this chapter. Its Figure 3 lists the guarantees, including Log Matching ("if two logs contain an entry with the same index and term, then the logs are identical in all entries up through the given index") and State Machine Safety. §5.4.1 defines "up-to-date" exactly as implemented here: "If the logs have last entries with different terms, then the log with the later term is more up-to-date. If the logs end with the same term, then whichever log is longer is more up-to-date." §5.4.2 states that "Raft never commits log entries from previous terms by counting replicas." The paper notes that in the normal case "a new entry can be replicated with a single round of RPCs to a majority of the cluster".
- The paper also states that a typical cluster has five servers, which tolerates two failures. That's this chapter's setup.

## Interview angle

1. "Explain how Raft replicates a write." Client to leader, leader appends to its log, AppendEntries to followers with the previous index and term, majority stored means committed, then apply and reply. *Likely follow-up:* when exactly can the client be told "done"? Only after commit, never after the leader's local append.
2. "Why can't a node with a stale log become leader?" Voters reject candidates whose log is less up to date. A committed entry is on a majority, and any electing majority overlaps it, so at least one voter refuses. *Likely follow-up:* what does "more up to date" mean, exactly? Compare the term of each log's last entry first; only if those are equal does the longer log win. A longer log from an older term loses.
3. "The leader crashes right after appending a write locally. Is the write lost?" Yes, but it was never committed or acknowledged, so no promise was broken. Part 2 of the demo shows it being overwritten. *Likely follow-up:* what does the client do then? It never got an acknowledgement, so it retries with the new leader. To make that safe, it sends an ID with each command so a retry is never applied twice.
4. "Two leaders during a partition: what stops data corruption?" Only one side has a majority, so only one leader can commit. The other's entries stay uncommitted and are discarded after healing. *Likely follow-up:* what happens to clients of the minority leader? Their writes never commit, so they time out and must retry against the majority side.
5. "Why does a Raft leader only commit entries from its own term by counting?" An old-term entry on a majority can still be overwritten (the paper's Figure 8). Committing a current-term entry after it makes both safe. *Likely follow-up:* how can an old-term entry be overwritten? A newer leader that never had it can win an election with votes from nodes that also lack it, and then replace it with its own entries.
6. "How many nodes for a Raft cluster, and why odd numbers?" 2f+1 nodes tolerate f failures. 4 nodes tolerate 1, the same as 3, while needing more votes. Commonly 3 or 5. More nodes make writes slower, since each needs a bigger majority. *Likely follow-up:* why not 7 nodes, to be safe? Each write would then need 4 acknowledgements instead of 3, so writes get slower. Choose the size from how many failures you must survive at once.
7. "How would you serve linearizable reads from a Raft cluster?" Route reads through the log (slow), or have the leader confirm it's still leader with a majority heartbeat before answering. Plain follower reads can be stale. *Likely follow-up:* why not let the leader just answer? A leader cut off by a partition may not know a newer one exists, so its answer could be stale. Hearing from a majority first proves it's still the leader.
8. "How would you test a consensus implementation?" Deterministic simulation with seeded randomness, injected crashes, partitions and message loss, and invariants checked after every step, exactly like part 4 of the demo. Then show the test fails when you remove a safety rule, which proves the test can actually catch bugs. *Likely follow-up:* which invariants would you check? At most one leader per term, and no two nodes ever applying different commands at the same log index.

## Red flags

What makes an interviewer mark you down on this topic:

- Acknowledging a write after the leader's local append instead of after commit.
- Electing a leader without checking its log is up to date.
- Committing an old-term entry just because a majority stores it.
- Serving reads from a leader without confirming it still has a majority.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Wait for a commit:** only tell clients "done" after commit. *Hint:* tick until `commit_index[leader_id] >= index`, with a limit.
2. **Safe reads:** refuse reads from a leader that might be stale. *Hint:* check the role, then count reachable nodes, just like a vote.

## Go further

- Diego Ongaro and John Ousterhout, [In Search of an Understandable Consensus Algorithm (Raft)](https://raft.github.io/raft.pdf): §5.3 log replication, §5.4 safety, Figure 8.
- Chapter [10 · Leader Election](../10-leader-election/): the election this chapter builds on.
- Chapter [11 · Write-Ahead Log](../11-write-ahead-log/): the single-node version of "append to a log, then apply".
