"""Demo: elect a leader, kill it, split the network, and see why timeouts are random.

SIMULATION: five nodes in one process, a network that is a lookup table (so a "partition" is
two groups that can't see each other), and time advanced in 10 ms ticks. Random timeouts come
from a seeded generator, so the output is the same on every run.
"""

from __future__ import annotations

import random

from leader_election import Cluster

SIZE = 5


def describe(cluster: Cluster) -> str:
    leaders = cluster.leaders()
    return ", ".join(f"node {node} (term {term})" for node, term in leaders) or "none"


def split_vote_trial(timeout_ms: tuple[float, float], trials: int) -> tuple[int, float]:
    """How many of `trials` fresh clusters fail to elect anyone within 2 s, and the average
    time to a leader among those that succeed."""
    rng = random.Random(7)
    failed, times = 0, []
    for _ in range(trials):
        took = Cluster(SIZE, rng, timeout_ms=timeout_ms).run_until_leader(limit_ms=2000)
        if took is None:
            failed += 1
        else:
            times.append(took)
    return failed, (sum(times) / len(times) if times else float("nan"))


def main() -> None:
    print(f"SIMULATION: {SIZE} nodes in memory, 10 ms ticks, heartbeats every 50 ms, "
          "election timeout 150-300 ms")
    print()

    cluster = Cluster(SIZE, random.Random(42))
    took = cluster.run_until_leader(limit_ms=2000)
    first_id, first_term = cluster.leaders()[0]
    print(f"[1/4] Start-up: leader after {took:.0f} ms -> {describe(cluster)}")

    for _ in range(50):
        cluster.tick()
    crash_at = cluster.now
    cluster.nodes[first_id].alive = False
    took = cluster.run_until_leader(limit_ms=2000)
    second_id, _ = cluster.leaders()[0]
    print(f"[2/4] Node {first_id} crashes at t={crash_at:.0f} ms. New leader {took:.0f} ms later "
          f"-> {describe(cluster)}")
    cluster.nodes[first_id].alive = True  # it restarts as a follower and catches up
    for _ in range(30):
        cluster.tick()
    print()

    others = [n.id for n in cluster.nodes if n.id != second_id]
    minority = {second_id, others[0]}
    majority = set(others[1:])
    cluster.partition(minority, majority)
    for _ in range(100):
        cluster.tick()
    during = describe(cluster)
    cluster.heal()
    for _ in range(10):
        cluster.tick()
    print(f"[3/4] Partition: nodes {sorted(minority)} cut off from {sorted(majority)} for 1 s")
    print(f"      during: nodes that believe they lead: {during}")
    print(f"      after healing: {describe(cluster)}")
    has_majority = len(majority) > SIZE // 2
    print("      The old leader never lost its belief while cut off. It only stepped down when it")
    if has_majority:
        print(f"      saw a higher term. Its side had {len(minority)} of {SIZE} votes, so it could "
              "not have been elected.")
    else:
        print(f"      saw a higher term. Each side had {len(minority)} of {SIZE} votes: neither "
              "could elect anyone.")
    print()

    trials = 100
    fixed_failed, _ = split_vote_trial((150, 150), trials)
    random_failed, random_avg = split_vote_trial((150, 300), trials)
    print(f"[4/4] {trials} fresh clusters each: can they elect anyone within 2 s?")
    print(f"      {'election timeout':<22}{'no leader':>10}{'avg time to leader':>20}")
    print(f"      {'fixed 150 ms':<22}{fixed_failed:>10}{'-':>20}")
    print(f"      {'random 150-300 ms':<22}{random_failed:>10}{random_avg:>17.0f} ms")
    print()
    print(f"RESULT: a crashed leader was replaced in {took:.0f} ms. During the partition "
          + ("two nodes" if has_majority else "neither side"))
    if has_majority:
        print("        believed they led, in different terms; only the majority side could act.")
    else:
        print("        had a majority, so no new leader was elected: the cluster could not act.")
    print(f"        With identical timeouts, {fixed_failed} of {trials} clusters never elected "
          f"anyone: every vote split.")


if __name__ == "__main__":
    main()
