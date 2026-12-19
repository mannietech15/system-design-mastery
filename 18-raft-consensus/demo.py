"""Demo: replicate writes, crash the leader, partition the cluster, then run 200 chaos tests.

SIMULATION: five nodes in one process, a network that is a lookup table, and time in 10 ms
ticks. Crashes and partitions are scheduled by seeded random generators, so the output is the
same on every run.
Pass --seed N to see a different run, such as `python demo.py --seed 7`.
"""

from __future__ import annotations

import argparse
import random

from raft import RaftCluster, safety_violations

RUNS, STEPS = 200, 600
SEED = 0  # the run shown in the README; --seed N adds N to every seed below


def settle(cluster: RaftCluster, ticks: int = 20) -> None:
    for _ in range(ticks):
        cluster.tick()


def leader_of(cluster: RaftCluster) -> int:
    cluster.run_until_leader(2000)
    return cluster.leaders()[0][0]


def logs(cluster: RaftCluster, node_ids: list[int]) -> str:
    return "  ".join(f"n{i}:{','.join(e.command.split()[-1] for e in cluster.logs[i]) or '-'}"
                     for i in node_ids)


def chaos(seed: int, check_log_on_vote: bool) -> tuple[int, int]:
    """Random crashes, restarts, partitions and writes. Returns (violations, entries applied)."""
    rng = random.Random(seed)
    cluster = RaftCluster(5, random.Random(seed * 7 + 1), check_log_on_vote=check_log_on_vote)
    for step in range(STEPS):
        if step % 5 == 0:
            for leader_id, _ in cluster.leaders():
                cluster.propose(leader_id, f"set k={step}")
        roll = rng.random()
        if roll < 0.02:
            rng.choice(cluster.nodes).alive = False
        elif roll < 0.05:
            for node in cluster.nodes:
                if not node.alive:
                    cluster.restart(node.id)  # it keeps its log: Raft stores it on disk
        elif roll < 0.07:
            ids = list(range(5))
            rng.shuffle(ids)
            cut = rng.randint(1, 4)
            cluster.partition(set(ids[:cut]), set(ids[cut:]))
        elif roll < 0.09:
            cluster.heal()
        cluster.tick()
    return safety_violations(cluster), max(len(a) for a in cluster.applied.values())


def main(seed: int = SEED) -> None:
    print("SIMULATION: 5 nodes in one process, 10 ms ticks, seeded crashes and partitions")
    print()

    cluster = RaftCluster(5, random.Random(4 + seed))
    leader = leader_of(cluster)
    for command in ("set x=1", "set x=2", "set y=7"):
        cluster.propose(leader, command)
    settle(cluster)
    print(f"[1/4] Leader n{leader} replicates 3 writes")
    print(f"      logs: {logs(cluster, list(range(5)))}")
    print(f"      committed on every node: {sorted(set(cluster.commit_index.values()))} "
          f"-> every node applied {cluster.applied[0]}")
    print()

    lost_index = cluster.propose(leader, "set z=9")  # appended, but never replicated...
    cluster.nodes[leader].alive = False  # ...because the leader dies before its next heartbeat
    new = leader_of(cluster)
    cluster.propose(new, "set z=5")
    settle(cluster)
    before = logs(cluster, [leader])
    cluster.restart(leader)
    settle(cluster)
    print(f"[2/4] n{leader} appends 'set z=9' at index {lost_index}, then crashes before "
          "sending it to anyone")
    print(f"      n{new} is elected and commits 'set z=5'. n{leader} restarts with {before}")
    print(f"      after catching up: {logs(cluster, [leader])}")
    print("      z=9 was never committed, so no client was ever told it succeeded")
    print()

    old = leader_of(cluster)
    others = [n.id for n in cluster.nodes if n.id != old]
    cluster.partition({old, others[0]}, set(others[1:]))
    accepted = [cluster.propose(old, f"set w={n}") for n in (1, 2)]
    settle(cluster, 60)
    stuck = cluster.commit_index[old]
    majority_leader = [i for i, _ in cluster.leaders() if i != old][0]
    cluster.propose(majority_leader, "set w=100")
    settle(cluster)
    cluster.heal()
    settle(cluster)
    kept = [e.command for e in cluster.logs[old]]
    print(f"[3/4] Partition: old leader n{old} + n{others[0]} (2 of 5) vs the other 3")
    print(f"      n{old} accepted writes at indexes {accepted} but its commit index stayed at "
          f"{stuck}: no majority")
    print(f"      the majority elected n{majority_leader} and committed 'set w=100'.")
    print(f"      After healing, n{old} {'kept' if 'set w=1' in kept else 'discarded'} its 2 "
          "uncommitted writes;")
    print(f"      every node applied the same {len(cluster.applied[old])} commands: "
          f"{safety_violations(cluster) == 0}")
    print()

    print(f"[4/4] {RUNS} chaos runs: {STEPS} ticks each of random crashes, restarts, "
          "partitions and writes")
    print("      Unsafe run = two nodes applied different commands at the same log position.")
    print(f"      {'vote rule':<40}{'unsafe runs':>14}")
    results = {}
    for label, check in (("Raft: candidate's log must be current", True),
                         ("ignore the logs when voting", False)):
        outcomes = [chaos(run_seed, check) for run_seed in range(seed, seed + RUNS)]
        results[check] = sum(1 for violations, _ in outcomes if violations)
        print(f"      {label:<40}{results[check]:>14}")
    print()
    print(f"RESULT: committed writes survived a leader crash and a partition. In {RUNS} chaos "
          f"runs Raft's")
    print(f"        voting rule allowed {results[True]} safety violations; without it, "
          f"{results[False]} runs ended with nodes")
    print("        disagreeing about what had been committed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Raft replication, crashes and chaos runs.")
    parser.add_argument("--seed", type=int, default=SEED,
                        help=f"number added to every seed and chaos run (default {SEED})")
    main(parser.parse_args().seed)
