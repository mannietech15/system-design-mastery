# 15 · Gossip Protocol

> Spread information to thousands of nodes with no coordinator, a few messages per node, and in a number of rounds that barely grows with cluster size.

![A real 16-node run, round by round](../assets/15-gossip-protocol.svg)

## The problem

A cluster of 5,000 nodes needs every node to know a few things: which nodes are alive, who owns which part of the hash ring (chapter 03), and the latest config version. Options:

- **One coordinator tells everyone.** It sends 5,000 messages per update, and when it goes down, nobody learns anything.
- **Everyone tells everyone.** 5,000 × 5,000 = 25 million messages per round.

**Gossip** does something closer to how rumours spread. Every node, every round, picks a random peer and swaps what it knows. No node is special, each node sends a constant number of messages per round, and news still reaches everyone quickly.

## How it works

**Rounds and random peers.** In each **round**, every live node picks **fanout** random peers (1 here) and exchanges its view with them. Here that's **push-pull**: both sides send what they know, so news travels in both directions.

**Versioned state.** Each piece of information is a key with a **version** number. When two views disagree, the higher version wins, and a tie goes to the larger value. That makes merging order-independent: it doesn't matter who heard what first, everyone ends up with the newest value.

**Why it's fast.** After round 1, a few nodes know; each of them tells someone in round 2, and so on. The number of informed nodes grows roughly geometrically at first, so the rounds needed grow with the **logarithm** of the cluster size. Going from 1,000 to 10,000 nodes adds about one round, not ten times as many.

**Failure detection.** Each node increments its own **heartbeat** counter every round, and that counter gossips around like any other key. If a node hasn't seen a peer's heartbeat rise for more than `timeout` rounds, it **suspects** that peer is dead. Gossip carries both the information and the evidence that its sources are alive.

## The code

All in [gossip.py](gossip.py):

- [`Node.merge`](gossip.py#L36-L44): higher version wins, and a tie goes to the larger value; a rising heartbeat records when that peer was last heard from.
- [`tick`](gossip.py#L82-L95): every live node bumps its heartbeat, then gossips with random peers. If a request is lost, the peer doesn't know to reply ([`_exchange`](gossip.py#L71-L80)). All exchanges in a round use the views **as they were at the start of the round**, so news can't hop several times within one round. An earlier draft of this chapter forgot that and made gossip look faster than it really is.
- [`_random_peers`](gossip.py#L97-L101): picks peers by index without building a list of everyone else, which would cost size × size per round. That's what made the 10,000-node run go from minutes to seconds.
- [`suspects`](gossip.py#L115-L122): the timeout rule.

## Run it

```bash
python demo.py
python demo.py --seed 7    # a different random run
python -m unittest
```

The demo is a simulation: all nodes live in one process, messages are dictionary copies, and message loss is a seeded coin flip. Real output:

![Animated recording of python demo.py](../assets/demos/15-gossip-protocol.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: nodes in one process, messages are dict copies, time is in rounds

[1/3] One node learns 'config = v2'. Each node gossips with 1 random peer per round.
         nodes   rounds until all know  log2(nodes)  messages per node
            10                       3          3.3                6.0
           100                       7          6.6               14.0
         1,000                      10         10.0               20.0
        10,000                      11         13.3               22.0

[2/3] 1,000 nodes again, but 30% of messages are lost and 20% of nodes have crashed
      rounds until every live node knows: 19 (vs 10 with no failures)

[3/3] Failure detection: node 7 of 50 crashes at round 20. Each node suspects a peer
      whose heartbeat counter hasn't risen for more than `timeout` rounds.
      With 20% message loss, how many (observer, healthy peer) pairs were ever
      wrongly suspected? 2,450 pairs are possible.
        timeout  first to notice  all noticed  wrong pairs
              2        +1 rounds    +9 rounds        2,447
              6        +1 rounds   +14 rounds          270

RESULT: 10,000 nodes learned an update in 11 rounds, each node sending 2 messages
        a round, and the rumour still spread with 30% loss and 20% of nodes dead.
        With a short timeout every node knew of the crash sooner (+9 vs +14 rounds),
        but 2,447 healthy pairs were wrongly suspected, against 270.
```
<!-- demo-output:end -->

What to notice:

- **Logarithmic growth.** Going from 10 to 10,000 nodes (1,000x) took the rounds from 3 to 11, close to log₂ of the cluster size, while each node sent 2 messages per round regardless of size.
- **Robustness.** With 30% of messages lost *and* 200 of the 1,000 nodes dead, the update still reached every live node in 19 rounds instead of 10. There was no retry logic and no failover code: randomness routes around failure by itself.
- **The detection trade-off.** With a 2-round timeout, every node knew of the crash within 9 rounds, but under 20% message loss almost every possible pair was wrongly suspected at some point (2,447 of 2,450). A 6-round timeout took 14 rounds and wrongly suspected 270. Look at its "first to notice" too: how can anyone notice a crash after 1 round with a 6-round timeout? By luck. One node had last heard fresh news of node 7 six rounds before the crash, so its timer was about to run out anyway. Had node 7 stayed healthy, that would have been one more false alarm. The diagram above shows the slow tail too: 12 of 16 after round 2, then 15, then 16.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`FANOUT = 2`**: every node gossips with 2 peers a round instead of 1. Twice as fast? Twice the messages?
   <details><summary>Answer</summary>

   <!-- predict: FANOUT = 1 => FANOUT = 2 -->
   ```text
   10,000                       8         13.3               32.0
   RESULT: 10,000 nodes learned an update in 8 rounds, each node sending 4 messages
   ```
   Neither. 10,000 nodes now take 8 rounds instead of 11, not 5 or 6, and each node sends 32 messages in all instead of 22, not 44. Doubling the per-round cost bought about a quarter fewer rounds: spreading is already logarithmic, so extra fanout mostly sends rumours to nodes that already know. It did help detection: with 2 heartbeat partners a round, the 6-round timeout made 0 false accusations instead of 270.
   </details>

2. **`LOSS, CRASHED = 0.7, 0.2`**: 70% of messages lost. Does the rumour still reach every live node?
   <details><summary>Answer</summary>

   <!-- predict: LOSS, CRASHED = 0.3, 0.2 => LOSS, CRASHED = 0.7, 0.2 -->
   ```text
   rounds until every live node knows: 54 (vs 10 with no failures)
   ```
   Yes, in 54 rounds instead of 10. A reply is only sent if the request arrived, so at this loss rate fewer than 1 exchange in 10 works in both directions. Gossip has no single path that can break: every round, every node that knows tries again with a new random peer, so loss slows it down but doesn't stop it. That's why systems use gossip for membership and cluster state, where "eventually, despite failures" matters more than "right now".
   </details>

3. **`TIMEOUTS = (2, 12)`**: compare the 2-round timeout with a 12-round one.
   <details><summary>Answer</summary>

   <!-- predict: TIMEOUTS = (2, 6) => TIMEOUTS = (2, 12) -->
   ```text
   12       +13 rounds   +20 rounds            0
   ```
   No false alarms, but the first node notices the crash only after 13 rounds and the last after 20, against 14 with a timeout of 6. That is the trade-off every failure detector makes: a longer timeout buys fewer wrong suspicions with a slower reaction to real deaths.
   </details>

## Trade-offs

| | Gossip | Central coordinator | Broadcast to all |
|---|---|---|---|
| Messages per node per round | Constant (fanout) | Coordinator: N | N |
| Time to reach everyone | ~log N rounds | One send per node | One round |
| Single point of failure | None | The coordinator | None |
| Consistency | Eventual, probabilistic | Immediate | Immediate if nothing is lost |

- **The last few nodes are slow.** Early rounds inform many nodes each; the final stragglers are found only when someone happens to pick them. *Pull* helps here, because uninformed nodes ask, so push-pull beats pure push at the end.
- **Message size grows with state.** Sending your whole view every round is fine for small state. Real systems send compact digests ("here are my versions") first and only the entries the other side is missing.
- **One writer per key.** "Higher version wins" assumes each key has one writer (a node's own heartbeat or status). If two nodes write the same key with the same version, the tie rule keeps every node in agreement, but only by throwing one of the writes away, silently. Without a tie rule, views could disagree forever. For data you can't lose, use per-node keys.
- **Suspicion should be cautious.** A simple timeout confuses "slow" with "dead". Under message loss or a long GC pause, healthy nodes get suspected. Real protocols add indirect checks and a suspicion phase before declaring a node dead.
- **Anyone in the gossip can lie.** A compromised node can spread false state everywhere. Authenticate cluster members.

## How it's done in production

- **SWIM** (the "Scalable Weakly-consistent Infection-style Process Group Membership" protocol) separates failure detection from spreading the news. It spreads membership updates by piggybacking them on the ping, ping-req and ack messages it already sends for failure detection, so dissemination costs no extra packets. The paper shows an update reaches the group within λ·log *n* protocol periods for a small constant λ. Its *suspicion* mechanism marks an unresponsive member "suspected" first, and declares it faulty only after a timeout, which the paper describes as trading a longer detection time for fewer false failure detections. That's the trade-off in part 3.
- **HashiCorp memberlist** is "based on SWIM", with additional extensions called **Lifeguard** that make it "more robust in the presence of slow message processing".
- **Apache Cassandra** gossips cluster state: every second, every node picks a random other node to exchange gossip endpoint state with, and also gossips with a seed node if it didn't happen to pick one.

## Interview angle

1. "How do thousands of nodes learn about membership changes without a central server?" Gossip: periodic exchanges with random peers, versioned state, and convergence in about log N rounds. *Likely follow-up:* what's the per-node cost? Constant messages per round, independent of N.
2. "Why does gossip converge in log N rounds?" The informed set grows roughly geometrically while most nodes are uninformed, then a pull phase mops up the stragglers. *Likely follow-up:* what does fanout change? A higher fanout means fewer rounds but more messages.
3. "How would you detect failed nodes with gossip?" Heartbeat counters gossiped like any other state, with suspicion after a timeout. Better: SWIM-style direct pings, indirect pings through other members, and a suspicion phase before declaring a node dead. *Likely follow-up:* why the indirect pings? A failed direct ping might be a problem on the path between two nodes, not with the target. Asking a few others to try separates "unreachable from me" from "dead".
4. "Your failure detector keeps flagging healthy nodes during GC pauses. What do you change?" Lengthen the timeout or add a suspicion phase, use indirect probes, or use an adaptive detector that learns each peer's normal delay. Accept slower detection in exchange. *Likely follow-up:* what are you trading away? Fewer false alarms for slower detection of real failures, so traffic keeps going to a dead node for longer.
5. "Gossip messages are getting huge. Why, and how do you fix it?" Full-state exchange grows with cluster size. Send digests of keys and versions first and transfer only the differences. Expire state for long-departed nodes. *Likely follow-up:* how do you forget a departed node safely? Gossip a tombstone that marks it as gone, and drop it only after every node has heard. Otherwise an old copy of its state can bring it back.
6. "A network partition splits the cluster in two. What does gossip do?" Each side converges on its own view and suspects the other side is dead. After healing, newer versions win and the views merge. Gossip doesn't decide who's right during a partition; that needs a majority (chapter 10). *Likely follow-up:* what if both sides changed the same key? "Newer version wins" keeps only one change. If both must survive, you need versions that detect conflicts, such as vector clocks, or data types that merge.
7. "How do new nodes join?" They need at least one contact: well-known seed nodes. They gossip with a seed, learn the membership, and then gossip normally. Seeds aren't special after that. *Likely follow-up:* what if every seed is down? Existing nodes keep gossiping with each other; only new joins fail. List several seeds, in different racks or zones.
8. "Gossip or a coordination service like ZooKeeper or etcd for cluster membership?" Coordination services give strongly consistent membership with a smaller maximum cluster size. Gossip scales to thousands of nodes with eventual consistency. Many systems use gossip for liveness and a consensus store for decisions that must be exact. *Likely follow-up:* give an example of splitting the two. Gossip spreads which nodes look alive, while a consensus store decides who owns each shard, so a gossip glitch can never make two nodes owners.

## Red flags

What makes an interviewer mark you down on this topic:

- One coordinator broadcasting to every node.
- A failure detector with one fixed short timeout and no suspicion phase.
- Assuming gossip gives immediate, consistent membership.
- Two writers for the same key, resolved only by version number.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Push-only gossip:** measure why push-pull wins. *Hint:* in `_exchange`, only the sender's view travels; compare rounds over several seeds.
2. **Declare the dead:** separate "suspected" from "dead". *Hint:* no new state needed: compare `round - last_heard` with `timeout + confirm`.

## Go further

- Das, Gupta and Motivala, [SWIM: Scalable Weakly-consistent Infection-style Process Group Membership Protocol](https://www.cs.cornell.edu/projects/Quicksilver/public_pdfs/SWIM.pdf): piggybacked dissemination and the suspicion mechanism.
- HashiCorp, [memberlist](https://github.com/hashicorp/memberlist): SWIM with Lifeguard extensions.
- Apache Cassandra, [Dynamo-style architecture](https://cassandra.apache.org/doc/latest/cassandra/architecture/dynamo.html): the gossip section.
