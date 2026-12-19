"""Tests for leader_election.py."""

from __future__ import annotations

import random
import unittest

from leader_election import Cluster, Role


def cluster(size: int = 5, seed: int = 1, **kwargs: tuple[float, float]) -> Cluster:
    return Cluster(size, random.Random(seed), **kwargs)


class ElectionTest(unittest.TestCase):
    def test_a_fresh_cluster_elects_exactly_one_leader(self) -> None:
        for seed in range(20):
            nodes = cluster(seed=seed)
            self.assertIsNotNone(nodes.run_until_leader(2000))
            self.assertEqual(len(nodes.leaders()), 1)

    def test_never_two_leaders_in_the_same_term(self) -> None:
        # The core safety property, checked after every tick across many runs and a partition.
        for seed in range(10):
            nodes = cluster(seed=seed)
            for step in range(300):
                if step == 100:
                    nodes.partition({0, 1}, {2, 3, 4})
                if step == 200:
                    nodes.heal()
                nodes.tick()
                terms = [term for _, term in nodes.leaders()]
                self.assertEqual(len(terms), len(set(terms)))

    def test_followers_adopt_the_leaders_term(self) -> None:
        nodes = cluster()
        nodes.run_until_leader(2000)
        for _ in range(10):
            nodes.tick()
        (_, term), = nodes.leaders()
        self.assertTrue(all(n.term == term for n in nodes.nodes))

    def test_a_crashed_leader_is_replaced_in_a_higher_term(self) -> None:
        nodes = cluster()
        nodes.run_until_leader(2000)
        (old, old_term), = nodes.leaders()
        nodes.nodes[old].alive = False
        self.assertIsNotNone(nodes.run_until_leader(2000))
        (new, new_term), = nodes.leaders()
        self.assertNotEqual(new, old)
        self.assertGreater(new_term, old_term)

    def test_a_restarted_follower_leaves_the_healthy_leader_alone(self) -> None:
        # Regression for #195: it came back with the deadline from before its crash, long past,
        # and started an election at once in 907 of 1,000 clusters.
        for seed in range(100):
            nodes = cluster(seed=seed)
            nodes.run_until_leader(5000)
            (leader, term), = nodes.leaders()
            follower = (leader + 1) % 5
            nodes.nodes[follower].alive = False
            for _ in range(100):
                nodes.tick()
            nodes.restart(follower)
            for _ in range(100):
                nodes.tick()
            self.assertEqual(nodes.leaders(), [(leader, term)], f"seed {seed}")

    def test_a_crashed_leader_restarts_as_a_follower_and_keeps_its_vote(self) -> None:
        nodes = cluster()
        nodes.run_until_leader(2000)
        (old, term), = nodes.leaders()
        nodes.nodes[old].alive = False
        nodes.restart(old)
        node = nodes.nodes[old]
        self.assertEqual((node.alive, node.role), (True, Role.FOLLOWER))
        self.assertEqual((node.term, node.voted_for), (term, old))  # can't vote again this term

    def test_a_minority_side_cannot_elect_a_leader(self) -> None:
        nodes = cluster()
        nodes.run_until_leader(2000)
        (leader, _), = nodes.leaders()
        others = [n.id for n in nodes.nodes if n.id != leader]
        nodes.partition({others[0], others[1]}, {leader, others[2], others[3]})
        for _ in range(200):
            nodes.tick()
        self.assertTrue(all(nodes.nodes[i].role is not Role.LEADER for i in others[:2]))

    def test_an_old_leader_steps_down_after_the_partition_heals(self) -> None:
        nodes = cluster()
        nodes.run_until_leader(2000)
        (old, _), = nodes.leaders()
        others = [n.id for n in nodes.nodes if n.id != old]
        nodes.partition({old, others[0]}, set(others[1:]))
        for _ in range(100):
            nodes.tick()
        self.assertEqual(len(nodes.leaders()), 2)  # both sides believe
        nodes.heal()
        for _ in range(10):
            nodes.tick()
        self.assertEqual(len(nodes.leaders()), 1)
        self.assertIs(nodes.nodes[old].role, Role.FOLLOWER)

    def test_isolating_the_leader_lets_the_others_elect_a_new_one(self) -> None:
        nodes = cluster()
        nodes.run_until_leader(2000)
        (old, old_term), = nodes.leaders()
        nodes.partition({old})  # the leader alone; everyone else shares one group
        for _ in range(300):
            nodes.tick()
        new = [(i, term) for i, term in nodes.leaders() if i != old]
        self.assertEqual(len(new), 1)
        self.assertGreater(new[0][1], old_term)

    def test_majority_leader_stays_in_its_term_when_partition_heals(self) -> None:
        for seed in range(200):
            with self.subTest(seed=seed):
                nodes = cluster(seed=seed)
                self.assertIsNotNone(nodes.run_until_leader(2000))
                (old, old_term), = nodes.leaders()
                nodes.partition({old})
                for _ in range(200):
                    nodes.tick()
                    if len(nodes.leaders()) == 2:
                        break
                (new_leader,) = [leader for leader in nodes.leaders() if leader[0] != old]
                self.assertGreater(new_leader[1], old_term)

                nodes.heal()
                for _ in range(40):
                    nodes.tick()
                    self.assertIn(new_leader, nodes.leaders())
                self.assertEqual(nodes.leaders(), [new_leader])

    def test_a_new_partition_replaces_the_old_one(self) -> None:
        nodes = cluster()
        nodes.partition({0, 1}, {2, 3, 4})
        nodes.partition({0}, {1})  # 2, 3 and 4 are now "everyone else", apart from 1
        node = nodes.nodes
        self.assertFalse(nodes._reachable(node[0], node[1]))
        self.assertFalse(nodes._reachable(node[1], node[2]))
        self.assertTrue(nodes._reachable(node[2], node[4]))

    def test_partition_rejects_a_repeated_or_unknown_node(self) -> None:
        nodes = cluster()
        for groups in (({0}, {0, 1}), ({7},)):
            with self.subTest(groups=groups):
                with self.assertRaises(ValueError):
                    nodes.partition(*groups)

    def test_a_candidate_that_meets_a_higher_term_steps_down(self) -> None:
        # Raft, Figure 2: any message with a higher term turns the receiver into a follower of
        # that term. Before this rule the candidate kept campaigning on its stale term.
        cluster = Cluster(5, random.Random(1))
        cluster.partition({0, 1}, {2, 3, 4})  # it can't win, so no heartbeat will correct it
        candidate, voter = cluster.nodes[0], cluster.nodes[1]
        candidate.term, candidate.role, candidate.voted_for = 2, Role.CANDIDATE, 0
        voter.term = 5
        cluster._request_votes(candidate)
        self.assertEqual((candidate.term, candidate.role, candidate.voted_for),
                         (5, Role.FOLLOWER, None))

    def test_identical_timeouts_split_the_vote(self) -> None:
        self.assertIsNone(cluster(timeout_ms=(150, 150)).run_until_leader(2000))

    def test_a_single_node_elects_itself(self) -> None:
        nodes = cluster(size=1)
        self.assertIsNotNone(nodes.run_until_leader(1000))

    def test_non_integer_size_is_refused(self) -> None:
        # Regression for #142: a float size blew up inside range().
        for bad in (2.5, True, 0):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    Cluster(bad, random.Random(1))  # type: ignore[arg-type]

    def test_non_finite_or_non_positive_timing_is_refused(self) -> None:
        nan, inf = float("nan"), float("inf")
        for kwargs in ({"heartbeat_ms": nan}, {"heartbeat_ms": 0}, {"heartbeat_ms": -5},
                       {"timeout_ms": (150, inf)}, {"timeout_ms": (nan, 300)}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    Cluster(5, random.Random(1), **kwargs)
        nodes = cluster()
        for bad in (-1, nan, inf):
            with self.subTest(step_ms=bad):
                with self.assertRaises(ValueError):
                    nodes.tick(bad)


    def test_bad_configuration_raises(self) -> None:
        for kwargs in ({"timeout_ms": (0, 10)}, {"timeout_ms": (300, 150)},
                       {"timeout_ms": (150, 300), "heartbeat_ms": 200}):
            with self.assertRaises(ValueError):
                Cluster(5, random.Random(1), **kwargs)
        with self.assertRaises(ValueError):
            Cluster(0, random.Random(1))


if __name__ == "__main__":
    unittest.main()
