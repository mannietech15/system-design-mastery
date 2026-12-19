# 10 · Leader Election

> When the node in charge dies, let the others notice and agree on exactly one replacement, with no human involved.

![Raft roles and the partition from the demo](../assets/10-leader-election.svg)

## The problem

Many systems need one node in charge: the database primary that orders all writes, the scheduler that hands out jobs, the node that owns a lock table. Call it the **leader**. When it crashes, someone must take over within seconds, which rules out paging an engineer at 3 a.m.

The obvious idea, "if you haven't heard from the leader for a while, take over", fails in two ways. Several nodes can decide to take over at once. And a leader that is only *cut off*, not dead, keeps acting as leader while the others pick a new one. Leader election is about making both failures harmless.

## How it works

This chapter follows the election half of **Raft**, a widely used consensus algorithm.

**Three roles.** Every node is a **follower**, a **candidate** or the **leader**. The leader sends a **heartbeat** to everyone at regular intervals. A follower that hears nothing for its **election timeout** assumes the leader is gone and becomes a candidate.

**Terms.** Time is divided into numbered **terms**, and each election starts a new one. A candidate increments its term, votes for itself, and asks everyone else for a vote. Terms only go up, and they act like a logical clock: **any node that sees a higher term than its own knows it's out of date and steps down to follower**, even a leader.

**Majority votes.** Each node votes for at most one candidate per term, first come first served. A candidate needs votes from a **majority of all nodes**, counting ones it can't reach: 3 of 5. Two groups can't both contain a majority, so **at most one leader can win any given term**.

**Random timeouts.** If every follower waited exactly 150 ms, they'd all become candidates at the same instant, each vote for itself, and nobody would reach a majority. Then they'd all time out together again. Picking each timeout at random from a range (150-300 ms) means one node almost always wakes up first and wins before the others start.

## The code

All in [leader_election.py](leader_election.py). The network is an in-memory lookup, so `partition()` just puts nodes in groups that can't reach each other.

- [`restart`](leader_election.py#L84-L90): a crashed node comes back as a follower, whatever it was before, and waits a full timeout for a heartbeat. With its old, expired deadline it would start an election at once and unseat a healthy leader. It keeps its term and vote, so it can't vote twice in one term.
- [`_see_term`](leader_election.py#L97-L100): the single rule that resolves most conflicts. Higher term seen, so become a follower in that term.
- [`_send_heartbeats`](leader_election.py#L102-L111): followers reset their timers. If the leader meets a node with a higher term, it steps down.
- [`_request_votes`](leader_election.py#L113-L127): asks every reachable node for its vote. A candidate that meets a higher term stops at once and follows it, the same rule as `_see_term`. The one-vote-per-term check is [`_grants_vote`](leader_election.py#L129-L131).
- [`tick`](leader_election.py#L137-L157): every node whose timer expired becomes a candidate *in the same instant*, before any votes are counted. That's what lets identical timeouts produce split votes, as they would in a real cluster.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: five nodes in one process, time advanced in 10 ms ticks, and random timeouts from a seeded generator. Real output:

![Animated recording of python demo.py](../assets/demos/10-leader-election.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: 5 nodes in memory, 10 ms ticks, heartbeats every 50 ms, election timeout 150-300 ms

[1/4] Start-up: leader after 160 ms -> node 1 (term 1)
[2/4] Node 1 crashes at t=660 ms. New leader 190 ms later -> node 2 (term 2)

[3/4] Partition: nodes [0, 2] cut off from [1, 3, 4] for 1 s
      during: nodes that believe they lead: node 2 (term 2), node 4 (term 3)
      after healing: node 4 (term 3)
      The old leader never lost its belief while cut off. It only stepped down when it
      saw a higher term. Its side had 2 of 5 votes, so it could not have been elected.

[4/4] 100 fresh clusters each: can they elect anyone within 2 s?
      election timeout       no leader  avg time to leader
      fixed 150 ms                 100                   -
      random 150-300 ms              0              179 ms

RESULT: a crashed leader was replaced in 190 ms. During the partition two nodes
        believed they led, in different terms; only the majority side could act.
        With identical timeouts, 100 of 100 clusters never elected anyone: every vote split.
```
<!-- demo-output:end -->

What each part shows:

- **Failover time is roughly the election timeout.** The crashed leader was replaced 190 ms later: followers first had to notice the silence, then one won an election.
- **Two nodes believed they were leader at the same time.** Node 2 (term 2) was cut off with one follower. It kept believing it led, because nothing told it otherwise, while the majority side elected node 4 in term 3. The protocol doesn't prevent that belief. It prevents node 2 from *achieving* anything with it, because node 2 can't get a majority to accept its decisions. When the network healed, node 2 saw term 3 and stepped down.
- **Fixed timeouts deadlock the election.** In this simulation, nodes with identical timeouts become candidates in exactly the same tick, so 100 of 100 clusters never elected anyone. Real networks add small delays that would eventually break the tie, but slowly and unpredictably. Randomized timeouts elected a leader in 179 ms on average.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`SIZE = 4`**: an even number of nodes. The partition now splits them 2 and 2. Who leads during the split?
   <details><summary>Answer</summary>

   <!-- predict: SIZE = 5 => SIZE = 4 -->
   ```text
   during: nodes that believe they lead: node 2 (term 2)
   after healing: node 2 (term 7)
   saw a higher term. Each side had 2 of 4 votes: neither could elect anyone.
   ```
   Nobody new. A majority of 4 is 3, and neither half has 3, so the side without the old leader keeps starting elections it can never win: its term climbs while it waits. The old leader still *believes* it leads, but it can't reach a majority either, so in a real system none of its writes could commit. A 4-node cluster survives only 1 failure, the same as 3 nodes, and it can split evenly. That's why consensus clusters use odd sizes: 3, 5 or 7.
   </details>

## Trade-offs

| Election timeout | Short | Long |
|---|---|---|
| Failover after a real crash | Fast | Slow |
| Spurious elections from a GC pause or a network blip | More | Fewer |
| Must stay well above | heartbeat interval and network round trip | (same) |

- **"One leader per term" is not "one leader at a time".** As the demo shows, an old leader can still be acting while a new one is elected. Anything the leader touches outside the protocol, such as a lock-protected file or an external API, needs the **term number as a fencing token** (chapter 09), so the old leader's late actions get rejected.
- **Cluster size.** A majority of *n* is *n*/2 + 1 (rounded down for the division), so 5 nodes survive 2 failures but 4 nodes survive only 1, the same as 3. Use odd sizes.
- **A leader that is cut off should notice.** Here, the minority leader believed it led for the whole partition. A common improvement: a leader that hasn't heard from a majority for an election timeout steps down on its own.
- **Disruptive rejoiners.** A node isolated on its own keeps timing out and incrementing its term. When it reconnects, its high term forces the healthy leader to step down for no good reason. Some implementations add a "pre-vote" round: a node first checks it *could* win before bumping its term.
- **What this chapter leaves out:** the log. In full Raft, votes also check that the candidate's log is up to date, so a new leader can't lose committed writes. That's chapter 18.

## How it's done in production

- **Raft** (Ongaro and Ousterhout): the paper describes this election mechanism. Five servers is a typical cluster, tolerating two failures. Terms act as a logical clock, and a server with a stale term reverts to follower. Leaders send periodic heartbeats, which are AppendEntries messages with no log entries. Each server votes for at most one candidate per term, first come first served. Election timeouts are chosen randomly from a fixed interval, for example 150-300 ms, to make split votes rare.
- **Google's Bigtable** (2006 paper) elects its master with a lock instead of votes: "the master grabs a unique master lock in Chubby, which prevents concurrent master instantiations". To avoid a cut-off master, "the master kills itself if its Chubby session expires". That's the same idea as the leader stepping down when it can't reach a majority, delegated to a lock service that runs consensus itself.
- **Kubernetes** uses Lease objects so that control-plane components such as kube-scheduler and kube-controller-manager run with only one active instance at a time, and the others take over when the holder stops renewing.

## Interview angle

1. "How do nodes elect a leader?" Heartbeats, election timeouts, terms, one vote per term per node, and a majority to win. *Likely follow-up:* why random timeouts? To avoid split votes. Explain the fixed-timeout deadlock.
2. "Can two nodes be leader at the same time?" Two nodes can *believe* it, in different terms, during a partition. They can't both be elected in the same term, and only one can reach a majority. Anything external must check the term (fencing). *Likely follow-up:* what does the old leader do when it sees the newer term? It steps down to follower at once, and anything it tries in the old term is refused.
3. "Why must the cluster size be odd?" Majority is *n*/2 + 1, so a 4-node cluster needs 3 votes and survives 1 failure, the same as 3 nodes but with more hardware and more votes to collect. *Likely follow-up:* why not 2 nodes? A majority of 2 is 2, so losing either one stops the cluster: twice as many machines that can fail, and no more tolerance than 1.
4. "How fast is failover, and what sets it?" About the election timeout plus one election round. Shorter timeouts mean faster failover but more false elections during GC pauses or network blips. *Likely follow-up:* how do you choose the timeout? Several times the heartbeat interval, and longer than the pauses you actually see (GC, network). Measure those in production before shortening it.
5. "Leader election with a lock service instead of votes: how?" Every candidate tries to acquire the same lease, and the holder is leader. It must renew the lease, stop acting when it can't (as Bigtable's master does), and pass the lease's token as a fencing token to anything it writes. *Likely follow-up:* why use a lock service instead of running votes yourself? The hard part, agreement, is done by a store built on consensus that already gets it right. You only write the lease logic.
6. "What happens when a node that was isolated for a while rejoins?" With plain Raft, its inflated term can force the current leader to step down. A pre-vote round, where it first asks whether it could win, prevents that disruption. *Likely follow-up:* why did its term grow while it was isolated? It kept timing out and starting elections it couldn't win, adding one to its term each time.
7. "Your cluster spans three regions, 2 + 2 + 1 nodes. One region goes offline. What happens?" If the lost region had 2 nodes, the remaining 3 of 5 still form a majority and elect a leader. If you'd split 3 + 2 across two regions instead, losing the 3-node region leaves no majority at all. Spread nodes so no single region holds a majority. *Likely follow-up:* what does spreading across regions cost? Every commit needs a majority, so each write waits for at least one other region, adding that round trip to every write.
8. "Why not let the node with the lowest ID always win?" A deterministic rank means a low-ID node that is flaky keeps winning and failing. Every node must also wait for higher-ranked nodes to time out, which slows failover. The Raft authors say they tried a ranking scheme and found randomized timeouts simpler. *Likely follow-up:* how do randomized timeouts avoid split votes? Usually one node times out well before the others and collects votes before they even start. The demo shows identical timeouts deadlocking 100 of 100 elections.

## Red flags

What makes an interviewer mark you down on this topic:

- Fixed election timeouts, so votes split repeatedly.
- Even cluster sizes, or no reasoning about what a majority is.
- Assuming only one node ever believes it's leader.
- No fencing for anything the leader writes outside the cluster.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Check quorum:** make a cut-off leader step down on its own. *Hint:* in `_send_heartbeats`, count reachable nodes and remember the last time a majority answered.
2. **Count elections:** measure how often the cluster re-elects. *Hint:* count in `tick`, where nodes become candidates.

## Go further

- Diego Ongaro and John Ousterhout, [In Search of an Understandable Consensus Algorithm (Raft)](https://raft.github.io/raft.pdf), §5.1-5.2: roles, terms and leader election.
- Chang et al., [Bigtable: A Distributed Storage System for Structured Data](https://static.googleusercontent.com/media/research.google.com/en//archive/bigtable-osdi06.pdf) (OSDI 2006), §5: the master lock in Chubby.
- Kubernetes, [Leases](https://kubernetes.io/docs/concepts/architecture/leases/): leader election for control-plane components.
- Chapter [09 · Distributed Lock](../09-distributed-lock/): fencing tokens, which terms can serve as.
