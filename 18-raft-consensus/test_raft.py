"""Tests for raft.py."""

from __future__ import annotations

import random
import unittest

from raft import Entry, RaftCluster, Role, safety_violations


def elected(seed: int = 1) -> tuple[RaftCluster, int]:
    cluster = RaftCluster(5, random.Random(seed))
    cluster.run_until_leader(2000)
    return cluster, cluster.leaders()[0][0]


def settle(cluster: RaftCluster, ticks: int = 20) -> None:
    for _ in range(ticks):
        cluster.tick()


class ReplicationTest(unittest.TestCase):
    def test_writes_reach_every_node_in_order_and_commit(self) -> None:
        cluster, leader = elected()
        for command in ("a", "b", "c"):
            cluster.propose(leader, command)
        settle(cluster)
        self.assertTrue(all(applied == ["a", "b", "c"] for applied in cluster.applied.values()))
        self.assertEqual(set(cluster.commit_index.values()), {3})

    def test_only_a_leader_accepts_writes(self) -> None:
        cluster, leader = elected()
        follower = (leader + 1) % 5
        self.assertIsNone(cluster.propose(follower, "x"))

    def test_an_entry_is_not_committed_until_a_majority_stores_it(self) -> None:
        cluster, leader = elected()
        others = [n.id for n in cluster.nodes if n.id != leader]
        cluster.partition({leader, others[0]}, set(others[1:]))
        cluster.propose(leader, "x")
        settle(cluster, 3)
        self.assertEqual(cluster.commit_index[leader], 0)  # 2 copies of 5

    def test_a_lagging_follower_catches_up(self) -> None:
        cluster, leader = elected()
        lagging = (leader + 1) % 5
        cluster.nodes[lagging].alive = False
        for n in range(5):
            cluster.propose(leader, f"w{n}")
        settle(cluster)
        cluster.restart(lagging)
        settle(cluster)
        self.assertEqual(cluster.applied[lagging], [f"w{n}" for n in range(5)])


class SafetyTest(unittest.TestCase):
    def test_an_uncommitted_entry_on_a_crashed_leader_is_overwritten(self) -> None:
        cluster, leader = elected()
        cluster.propose(leader, "keep")
        settle(cluster)
        cluster.propose(leader, "lost")
        cluster.nodes[leader].alive = False
        cluster.run_until_leader(2000)
        new = cluster.leaders()[0][0]
        cluster.propose(new, "won")
        settle(cluster)
        cluster.restart(leader)
        settle(cluster)
        self.assertEqual([e.command for e in cluster.logs[leader]], ["keep", "won"])

    def test_a_candidate_with_a_shorter_log_cannot_win_a_vote(self) -> None:
        cluster = RaftCluster(3, random.Random(2))
        cluster.logs[1] = [Entry(1, "a"), Entry(1, "b")]
        voter, candidate = cluster.nodes[1], cluster.nodes[0]
        self.assertFalse(cluster._up_to_date(candidate, voter))
        self.assertTrue(cluster._up_to_date(voter, candidate))

    def test_a_later_last_term_beats_a_longer_log(self) -> None:
        cluster = RaftCluster(3, random.Random(3))
        cluster.logs[0] = [Entry(3, "new")]
        cluster.logs[1] = [Entry(1, "a"), Entry(1, "b"), Entry(1, "c")]
        self.assertTrue(cluster._up_to_date(cluster.nodes[0], cluster.nodes[1]))

    def test_chaos_never_breaks_safety_with_the_vote_rule(self) -> None:
        for seed in range(25):
            rng = random.Random(seed)
            cluster = RaftCluster(5, random.Random(seed + 100))
            for step in range(300):
                if step % 5 == 0:
                    for leader_id, _ in cluster.leaders():
                        cluster.propose(leader_id, f"s{step}")
                roll = rng.random()
                if roll < 0.03:
                    rng.choice(cluster.nodes).alive = False
                elif roll < 0.06:
                    for node in cluster.nodes:
                        if not node.alive:
                            cluster.restart(node.id)
                elif roll < 0.08:
                    cluster.partition({0, 1}, {2, 3, 4})
                elif roll < 0.10:
                    cluster.heal()
                cluster.tick()
            self.assertEqual(safety_violations(cluster), 0, f"seed {seed}")

    def test_safety_checker_detects_a_divergence(self) -> None:
        cluster = RaftCluster(3, random.Random(4))
        cluster.applied[0], cluster.applied[1] = ["a", "b"], ["a", "X"]
        self.assertEqual(safety_violations(cluster), 1)

    def test_leaders_role_is_reported(self) -> None:
        cluster, leader = elected()
        self.assertIs(cluster.nodes[leader].role, Role.LEADER)


if __name__ == "__main__":
    unittest.main()
