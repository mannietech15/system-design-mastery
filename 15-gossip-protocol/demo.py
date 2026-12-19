"""Demo: how fast gossip spreads, how it survives loss and crashes, and how it detects deaths.

SIMULATION: every node lives in one process, a "message" is a dict copy, message loss is a
seeded coin flip, and time is counted in rounds. Output is the same on every run.
Pass --seed N to see a different run, such as `python demo.py --seed 7`.
"""

from __future__ import annotations

import argparse
import math
import random

from gossip import Cluster

FANOUT = 1  # peers each node gossips with per round
LOSS, CRASHED = 0.3, 0.2  # part 2: share of messages lost and of nodes crashed
TIMEOUTS = (2, 6)  # part 3: a short and a long failure-detection timeout, in rounds
SEED = 0  # the run shown in the README; --seed N adds N to every seed below


def spread(size: int, loss: float = 0.0, crashed: float = 0.0,
           seed: int = SEED) -> tuple[int | None, int]:
    rng = random.Random(size + seed)
    cluster = Cluster(size, rng, fanout=FANOUT, loss=loss, heartbeats=False)
    for node in rng.sample(cluster.nodes[1:], int(size * crashed)):
        node.alive = False
    cluster.set(0, "config", "v2")
    rounds = cluster.rounds_until_all_know("config", "v2")
    return rounds, cluster.messages


def main(seed: int = SEED) -> None:
    print("SIMULATION: nodes in one process, messages are dict copies, time is in rounds")
    print()

    print(f"[1/3] One node learns 'config = v2'. Each node gossips with {FANOUT} random "
          f"peer{'s' if FANOUT > 1 else ''} per round.")
    print(f"      {'nodes':>8}{'rounds until all know':>24}{'log2(nodes)':>13}"
          f"{'messages per node':>19}")
    results = {}
    for size in (10, 100, 1000, 10_000):
        rounds, messages = spread(size, seed=seed)
        results[size] = (rounds, messages / size)
        print(f"      {size:>8,}{rounds:>24}{math.log2(size):>13.1f}"
              f"{messages / size:>19.1f}")
    print()

    clean, _ = spread(1000, seed=seed)
    lossy, _ = spread(1000, loss=LOSS, crashed=CRASHED, seed=seed)
    print(f"[2/3] 1,000 nodes again, but {LOSS:.0%} of messages are lost and {CRASHED:.0%} of "
          "nodes have crashed")
    print(f"      rounds until every live node knows: {lossy} (vs {clean} with no failures)")
    print()

    print("[3/3] Failure detection: node 7 of 50 crashes at round 20. Each node suspects a peer")
    print("      whose heartbeat counter hasn't risen for more than `timeout` rounds.")
    print("      With 20% message loss, how many (observer, healthy peer) pairs were ever")
    print(f"      wrongly suspected? {50 * 49:,} pairs are possible.")
    print(f"      {'timeout':>9}{'first to notice':>17}{'all noticed':>13}"
          f"{'wrong pairs':>13}")
    detection = {}
    for timeout in TIMEOUTS:
        cluster = Cluster(50, random.Random(9 + seed), fanout=FANOUT, loss=0.2, timeout=timeout)
        wrong, noticed = set(), {}
        for _ in range(60):
            if cluster.round == 20:
                cluster.nodes[7].alive = False
            cluster.tick()
            dead = {n.id for n in cluster.nodes if not n.alive}
            for node in cluster.nodes:
                if not node.alive:
                    continue
                suspected = cluster.suspects(node.id)
                wrong |= {(node.id, peer) for peer in suspected - dead}  # healthy, suspected
                if 7 in dead and 7 in suspected and node.id not in noticed:
                    noticed[node.id] = cluster.round
        false_alarms = len(wrong)
        first, last = min(noticed.values()) - 20, max(noticed.values()) - 20
        detection[timeout] = (first, last, false_alarms)
        print(f"      {timeout:>9}{f'+{first} rounds':>17}{f'+{last} rounds':>13}"
              f"{false_alarms:>13,}")
    print()
    rounds_10k, per_node_10k = results[10_000]
    print(f"RESULT: 10,000 nodes learned an update in {rounds_10k} rounds, each node sending "
          f"{per_node_10k / rounds_10k:.0f} messages")
    print(f"        a round, and the rumour still spread with {LOSS:.0%} loss and {CRASHED:.0%} "
          "of nodes dead.")
    short, long = detection[TIMEOUTS[0]], detection[TIMEOUTS[1]]
    print(f"        With a short timeout every node knew of the crash sooner (+{short[1]} vs "
          f"+{long[1]} rounds),")
    print(f"        but {short[2]:,} healthy pairs were wrongly suspected, against {long[2]:,}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Gossip spread, loss and failure detection.")
    parser.add_argument("--seed", type=int, default=SEED,
                        help=f"number added to every seed the demo uses (default {SEED})")
    main(parser.parse_args().seed)
