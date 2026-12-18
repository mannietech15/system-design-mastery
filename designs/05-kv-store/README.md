# Design 05 · A Key-Value Store You Can't Break

A distributed key-value store makes one promise that is easy to say and hard to keep: it behaves like a single dict, even though the data lives on many machines that crash and lose touch with each other. You can't prove that by reading the code, and normal tests won't catch it, because the bugs only show up when a fault lands at the wrong moment. So this design does what Jepsen does to real databases. It runs the store under seeded chaos, records every request and every answer, and hands that history to a checker that knows nothing about the store. The checker asks one question: could a plain dict have given every one of these answers?

It's the strongly consistent answer to the [key-value store mock interview](../../interviews/04-key-value-store.md). The interview walks through a Dynamo-style store (quorums, no leader); this design runs the other branch it mentions, a consensus group per shard, which is how etcd and TiKV work.

## The design

![Clients send get, set and append requests. A hash ring (chapter 03) sends each key to one of three shards, and each shard is a Raft group (chapter 18) of a leader and two followers that agree on one log. Every replica applies that log through a dedupe store (chapter 13), so a retried request changes the data once. A seeded chaos runner crashes nodes and cuts them off from each other. Every request is recorded with when it was invoked and when it was answered, and the checker asks whether one order of all of them explains every answer.](../../assets/designs/05-kv-store.svg)

One idea carries the whole design: **every read and every write goes through the log.**

- **Route:** a **hash ring** sends each key to one **shard**, a group of 3 replicas that owns a slice of the keys.
- **Agree:** each shard is a **Raft group**. A client sends its request to the shard's leader, which appends it to a log that the replicas copy in order. A request counts as done only once a majority stores it, which is what makes it survive a crash.
- **Apply once:** every replica builds its data only by applying the log, in order. A client that gets no answer retries with the same request id, so the same request can land in the log twice. Each replica drops the second copy.
- **Check:** every request is recorded with the moment it was **invoked** and the moment its answer came back (or "never", if the client gave up). The history is **linearizable** if there is one order of all the requests that (a) respects real time: if A was answered before B was sent, A comes first; and (b) gives exactly the answers a plain dict would give in that order. Requests that overlapped in time may go either way.

## Built from three chapters

Nothing here is re-implemented. Each part is imported, unchanged, from the chapter that teaches it:

| Part | Chapter | Its job in this design |
|---|---|---|
| Routing | [03](../../03-consistent-hashing/) | The hash ring maps every key to one of the shards |
| Replication | [18](../../18-raft-consensus/) | Each shard is a Raft group: one log, a leader that is re-elected when it fails, and a commit rule that never loses an entry a majority stored. Chapter 18 builds on [chapter 10](../../10-leader-election/)'s simulated network, which is how nodes crash and get cut off |
| Dropping retries | [13](../../13-idempotency-and-retries/) | Each replica runs every request through an idempotency store keyed by request id, so a duplicate gets the first answer back and changes nothing |

The client's ack rule, the chaos runner and the checker are this design's own code, because they are the design.

## The code

Three files: the store, the chaos that attacks it, and the checker that judges it. The checker has its own file because it shouldn't know anything about the store.

- [kv_store.py](kv_store.py), 184 lines. [Lines 27 to 36](kv_store.py#L27-L36) import the three chapters.
  - [`Replica`](kv_store.py#L43-L73): one node's data, built only from the log. Note [lines 51 to 53](kv_store.py#L51-L53): the dedupe store's clock is the *log position*, not the time. Replicas apply the log at different moments, so with a wall clock one replica could forget a request id before it meets the retry and another after, and their data would differ. The tests show exactly that happening.
  - [`_send`](kv_store.py#L133-L151): asks a node that believes it's leader to append the request. [Lines 141 to 145](kv_store.py#L141-L145) are the first bug the demo switches on: answer a read from that node's own copy, skipping the log.
  - [`_poll`](kv_store.py#L162-L177): the ack rule. "My index is committed" is not enough: if the leader lost its job, a new leader may have put a *different* request at that index. [Lines 165 to 171](kv_store.py#L165-L171) accept the answer only if the entry there still has the term it was proposed in, which by Raft's log matching rule means it's the same entry. Otherwise the client sends the request again, with the same id.
- [chaos.py](chaos.py), 64 lines. [`run_chaos`](chaos.py#L24-L48) runs 6 clients, one request at a time each, for 3 simulated seconds while [`_fault`](chaos.py#L51-L64) crashes nodes, restarts them and cuts one node off from its group. Then everything heals and every open request either gets its answer or gives up.
- [linearizability.py](linearizability.py), 106 lines. [`linearizable`](linearizability.py#L45-L72) searches for one order that fits: try each request that may go next, recurse, back up on a contradiction, and remember states that already failed. [`failing_keys`](linearizability.py#L75-L80) checks one key at a time, which is enough: a history is linearizable if and only if every key's history is. [`shrink`](linearizability.py#L91-L106) drops requests while the history still fails, but never a write that a remaining read saw, so the proof it prints is honest.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: nodes are objects, the network is chapter 10's simulated one, time is a number the code moves forward, and every crash and partition comes from a fixed seed. A crashed node keeps its log, as if it were on disk; [chapter 11](../../11-write-ahead-log/) does the disk part for real. Real output:

![Animated recording of python demo.py](../../assets/demos/designs/05-kv-store.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: a key-value store of 3 shards x 3 replicas, built from chapters 03, 13 and 18

[1/4] No faults. Each key lives on one shard; each shard is a Raft group.
      k0 -> shard-2
      k1 -> shard-1
      k2 -> shard-0
      k3 -> shard-1
      set k0 'a,', append k0 'b,', get k0 -> 'a,b,'
      the 3 replicas of shard-2 hold: ['a,b,', 'a,b,', 'a,b,']

[2/4] Faults: 50 seeded runs of 3 seconds each, then a calm stretch.
      operations 8,116, client gave up on 29, crashes 168, partitions 181
      retries sent 708, duplicate copies dropped 168, Raft safety violations 0
      checker: 50 of 50 runs linearizable

[3/4] Bug 1: a leader answers reads from its own copy (local_reads=True).
      operations 11,256, client gave up on 40, crashes 162, partitions 186
      retries sent 858, duplicate copies dropped 221, Raft safety violations 0
      checker: 21 of 50 runs linearizable
      shortest history no single order explains (3 operations):
        client 4  set k2 '131,'              invoked 1, answered 2
        client 0  append k2 '136,'           invoked 3, answered 4
        client 1  get k2 -> '131,'           invoked 5, answered 6

[4/4] Bug 2: replicas don't drop duplicate requests (dedupe=False).
      operations 8,116, client gave up on 29, crashes 168, partitions 181
      retries sent 708, duplicate copies dropped 0, Raft safety violations 0
      checker: 43 of 50 runs linearizable
      shortest history no single order explains (3 operations):
        client 3  set k1 '52,'               invoked 1, answered 2
        client 2  append k1 '53,'            invoked 3, answered 5
        client 3  get k1 -> '52,53,53,53,'   invoked 4, answered 6

RESULT: the store passed the checker on 50 of 50 seeded runs. Reads from a leader's own copy
        failed 29; skipping dedupe failed 7. The checker knows nothing about Raft:
        it only asks whether one plain dict could have given every answer the clients saw.
```
<!-- demo-output:end -->

What to notice:

- **Part 2: thousands of faults, zero wrong answers.** Across 50 runs, 168 crashes and 181 partitions forced 708 retries, and 168 times a retried request reached the log twice. Each replica dropped those copies. The checker found one valid order for every run. 29 requests got no answer at all before the client gave up; the checker allows each of them to have happened or not.
- **Part 3: Raft was fine, the reads were not.** Raft safety violations stayed at 0, yet 29 of 50 runs failed. The proof: `131,` was written and acknowledged, then `136,` was appended and acknowledged, and a later read still returned `131,`. An old leader, cut off by a partition or just restarted after a crash, still believes it's leader, and its own copy misses every write the majority made since. Consensus protects the log; it can't protect a read that skips it.
- **Part 4: a retry is a second request.** Without dedupe, 7 of 50 runs failed. One append of `53,` shows up three times in a read. Appending is not safe to repeat, and a client that never heard back has to retry, even though the first copy may already have committed. Notice that `set` alone would never have shown this bug, because writing the same value twice gives the same data. That's why the workload includes `append`.
- **The proofs are short.** Each run records about 160 requests, but `shrink` cut each failure down to the 3 requests that contradict each other. A proof you can read in five seconds is a bug report someone will fix.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`FAULT_CHANCE = 0.0`**: no crashes, no partitions. Does the checker still catch the two bugs?
   <details><summary>Answer</summary>

   <!-- predict: FAULT_CHANCE = 0.05 => FAULT_CHANCE = 0.0 -->
   ```text
   retries sent 0, duplicate copies dropped 0, Raft safety violations 0
   failed 0; skipping dedupe failed 0. The checker knows nothing about Raft:
   ```
   No: both bugs pass all 50 runs. With no faults the leader never changes, so its own copy is never stale, and nothing ever times out, so nothing is retried. Both bugs are real, and a test suite without faults ships both of them. This is why the checker is only as good as the chaos you give it.
   </details>

2. **`SHARDS, REPLICAS = 3, 5`**: five copies of every shard instead of three. Do stale reads go away?
   <details><summary>Answer</summary>

   <!-- predict: SHARDS, REPLICAS = 3, 3 => SHARDS, REPLICAS = 3, 5 -->
   ```text
   failed 30; skipping dedupe failed 4. The checker knows nothing about Raft:
   ```
   No: 30 of 50 runs still fail with reads from a leader's own copy. More replicas make the data harder to lose, but a cut-off leader still believes it's leader and still answers from what it has. Replication doesn't fix a read path that skips the log.
   </details>

3. **`FAULT_CHANCE = 0.2`**: four times as many faults. How short can a proof get?
   <details><summary>Answer</summary>

   <!-- predict: FAULT_CHANCE = 0.05 => FAULT_CHANCE = 0.2 -->
   ```text
   shortest history no single order explains (2 operations):
   client 4  append k0 '1,'             invoked 1, answered 2
   client 5  get k0 -> None             invoked 3, answered 4
   operations 5,331, client gave up on 25, crashes 590, partitions 722
   ```
   Two requests. An append was acknowledged, and a read that started after it found nothing at all: the read reached an old leader that had missed the append completely. Meanwhile the correct store still passes 50 of 50 runs, through 590 crashes and 722 partitions.
   </details>

## How it's done in production

- **Raft's own paper says reads need care.** Section 8 of the [extended Raft paper](https://raft.github.io/raft.pdf): "Read-only operations can be handled without writing anything into the log. However, with no additional measures, this would run the risk of returning stale data, since the leader responding to the request might have been superseded by a newer leader of which it is unaware." Part 3 of the demo is that sentence, measured. This design takes the simplest fix, a read goes through the log; the paper's cheaper fix is below.
- **Retries and serial numbers.** Same section: if the leader "crashes after committing the log entry but before responding to the client, the client will retry the command with a new leader, causing it to be executed a second time. The solution is for clients to assign unique serial numbers to every command." The paper's state machine keeps the latest serial number per client; this design remembers each request id for a window of log entries, using chapter 13's store. Either way the decision depends only on the log, so every replica makes the same one.
- **etcd** is a key-value store built on Raft, and its [API guarantees](https://etcd.io/docs/v3.5/learning/api_guarantees/) say "etcd ensures linearizability for all other operations by default", and that "Linearizability comes with a cost, however, because linearized requests must go through the Raft consensus process." Clients can ask for `serializable` reads instead, "which may access stale data with respect to quorum". Its [API reference](https://etcd.io/docs/v3.5/learning/api/) says "By default, Range is linearizable; it reflects the current consensus of the cluster", while "a serializable range request is served locally without needing to reach consensus with other nodes in the cluster." That serializable read is this design's `local_reads=True`, offered as a deliberate trade, not a bug.
- **TiKV** splits its data into ranges called Regions, each with its own Raft group, the same shape as this design's shards. From its [Multi-Raft page](https://tikv.org/deep-dive/scalability/multi-raft/): "Here Multi-Raft only means we manage multiple Raft consensus groups on one node."
- **Real checkers.** [Knossos](https://github.com/jepsen-io/knossos), Jepsen's checker, "Verifies the linearizability of experimentally accessible histories." [Porcupine](https://github.com/anishathalye/porcupine) "is a fast linearizability checker used in both academia and industry for testing the correctness of distributed systems", and its documentation shows the operations of each key in a separate partition, as `failing_keys` checks them. Checking one key at a time is sound because of what [Horn and Kroening](https://arxiv.org/abs/1504.00204) call "Herlihy and Wing's locality principle": "a concurrent system is linearizable if and only if all of its constituent parts (so-called objects) are linearizable".

## What this design leaves out

Each of these is a good interview follow-up:

- **Cheaper linearizable reads.** Sending every read through the log costs a log entry per read. Raft's paper (section 8) describes the alternative: a leader first commits "a blank no-op entry into the log at the start of its term", so it knows what is committed, then exchanges "heartbeat messages with a majority of the cluster before responding to read-only requests", to check it hasn't been replaced. Or it can rely on heartbeats as a lease, "but this would rely on timing for safety (it assumes bounded clock skew)".
- **The no-op at the start of a term.** Chapter 18's leaders don't write one. One effect you can see in the tests: after a new leader is elected, an entry committed in an earlier term is applied on some replicas but not yet on others, until the leader commits something of its own. That's Raft's rule, from section 5.4.2: "Only log entries from the leader's current term are committed by counting replicas". The data is never wrong, only late, and the next request through the log brings every replica level.
- **Real disks.** A crashed node here keeps its log in memory, as if it were on disk. [Chapter 11](../../11-write-ahead-log/) shows the real version: fsync before acknowledging, and a test that kills a real writer process mid-write.
- **Moving shards.** The ring is fixed for a whole run. Adding a shard means moving keys between Raft groups while both keep serving, which is the hardest part of a real Multi-Raft system.
- **Transactions across keys.** Linearizability is about single keys. A transfer that must change two keys at once, maybe on two shards, needs a transaction protocol on top.

## Go further

- [In Search of an Understandable Consensus Algorithm (Extended Version)](https://raft.github.io/raft.pdf), Ongaro and Ousterhout: section 8 covers client retries and linearizable reads; section 5.4.2 the commit rule.
- [Jepsen: Linearizability](https://jepsen.io/consistency/models/linearizable): the consistency model this design checks, with its formal definition.
- [etcd API guarantees](https://etcd.io/docs/v3.5/learning/api_guarantees/): linearizable and serializable reads in a production Raft store.
- [Porcupine](https://github.com/anishathalye/porcupine) and [Knossos](https://github.com/jepsen-io/knossos): real linearizability checkers.
- [Horn and Kroening, Faster linearizability checking via P-compositionality](https://arxiv.org/abs/1504.00204): why checking each key separately is enough, and how to do it fast.
- [Chapter 18](../../18-raft-consensus/), [chapter 03](../../03-consistent-hashing/) and [chapter 13](../../13-idempotency-and-retries/): the three parts this design imports.
