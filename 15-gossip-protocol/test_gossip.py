"""Tests for gossip.py."""

from __future__ import annotations

import random
import unittest

from gossip import Cluster, Node


class NodeMergeTest(unittest.TestCase):
    def test_higher_version_wins_and_lower_is_ignored(self) -> None:
        node = Node(0, view={"k": (2, "new")})
        node.merge({"k": (1, "old")}, now=5)
        self.assertEqual(node.view["k"], (2, "new"))
        node.merge({"k": (3, "newer")}, now=5)
        self.assertEqual(node.view["k"], (3, "newer"))

    def test_a_tie_is_broken_the_same_way_whatever_the_order(self) -> None:
        for first, second in (((1, "A"), (1, "B")), ((1, "B"), (1, "A"))):
            node = Node(0, view={"k": first})
            node.merge({"k": second}, now=5)
            with self.subTest(first=first):
                self.assertEqual(node.view["k"], (1, "B"))

    def test_a_rising_heartbeat_records_when_the_peer_was_heard(self) -> None:
        node = Node(0)
        node.merge({"hb:4": (7, "")}, now=12)
        self.assertEqual(node.last_heard[4], 12)


class SpreadTest(unittest.TestCase):
    def test_everyone_learns_an_update(self) -> None:
        cluster = Cluster(200, random.Random(1), heartbeats=False)
        cluster.set(0, "k", "v")
        self.assertIsNotNone(cluster.rounds_until_all_know("k", "v"))
        self.assertEqual(cluster.knows("k", "v"), 200)

    def test_rounds_grow_slowly_with_cluster_size(self) -> None:
        def rounds(size: int) -> int:
            cluster = Cluster(size, random.Random(size), heartbeats=False)
            cluster.set(0, "k", "v")
            return cluster.rounds_until_all_know("k", "v")

        # 100x more nodes should need only a few more rounds, nowhere near 100x.
        self.assertLessEqual(rounds(2000) - rounds(20), 6)

    def test_a_newer_value_replaces_an_older_one_everywhere(self) -> None:
        cluster = Cluster(50, random.Random(2), heartbeats=False)
        cluster.set(0, "k", "v1")
        cluster.rounds_until_all_know("k", "v1")
        cluster.set(9, "k", "v2")
        self.assertIsNotNone(cluster.rounds_until_all_know("k", "v2"))

    def test_two_writers_of_one_key_still_converge(self) -> None:
        # Regression for #54: both writes were version 1 and neither replaced the other, so
        # which value a node kept depended on who it heard from first, forever.
        cluster = Cluster(10, random.Random(1), fanout=2, heartbeats=False)
        cluster.set(0, "leader", "A")
        cluster.set(5, "leader", "B")
        self.assertIsNotNone(cluster.rounds_until_all_know("leader", "B"))
        self.assertEqual(cluster.knows("leader", "A"), 0)

    def test_spreads_despite_loss_and_crashes(self) -> None:
        rng = random.Random(3)
        cluster = Cluster(300, rng, loss=0.3, heartbeats=False)
        for node in cluster.nodes[100:160]:
            node.alive = False
        cluster.set(0, "k", "v")
        self.assertIsNotNone(cluster.rounds_until_all_know("k", "v", limit=60))

    def test_a_lost_request_gets_no_reply(self) -> None:
        # Regression for #199: the peer answered a request it never received.
        class LoseFirst(random.Random):
            draws = [0.0, 0.9]  # the request is lost; a reply, if one were sent, would arrive

            def random(self) -> float:
                return self.draws.pop(0)

        cluster = Cluster(2, LoseFirst(), loss=0.5, heartbeats=False)
        cluster.set(0, "a", "1")
        cluster.set(1, "b", "2")
        first, second = cluster.nodes
        cluster._exchange(first, second, {n.id: dict(n.view) for n in cluster.nodes})
        self.assertEqual((first.view, second.view), ({"a": (1, "1")}, {"b": (1, "2")}))
        self.assertEqual(cluster.messages, 1)

    def test_each_node_sends_two_messages_per_round(self) -> None:
        cluster = Cluster(100, random.Random(4), heartbeats=False)
        cluster.tick()
        self.assertEqual(cluster.messages, 200)  # fanout 1, push and pull

    def test_peers_are_never_the_node_itself(self) -> None:
        cluster = Cluster(5, random.Random(5), fanout=4, heartbeats=False)
        for node_id in range(5):
            self.assertNotIn(node_id, cluster._random_peers(node_id))

    def test_knows_empty_value_ignores_nodes_missing_key(self) -> None:
        cluster = Cluster(10, random.Random(1), heartbeats=False)
        cluster.nodes[0].view["hb:0"] = (1, "")
        self.assertEqual(cluster.knows("hb:0", ""), 1)
        rounds = cluster.rounds_until_all_know("hb:0", "")
        self.assertIsNotNone(rounds)
        self.assertGreater(rounds, 0)
        self.assertEqual(cluster.knows("hb:0", ""), 10)

    def test_knows_respects_liveness_and_missing_non_empty_values(self) -> None:
        cluster = Cluster(4, random.Random(1), heartbeats=False)
        cluster.nodes[0].view["hb:0"] = (1, "")
        cluster.nodes[0].alive = False
        self.assertEqual(cluster.knows("hb:0", ""), 0)
        self.assertEqual(cluster.knows("hb:0", "alive"), 0)


class FailureDetectionTest(unittest.TestCase):
    def test_a_crashed_node_becomes_suspected_by_everyone(self) -> None:
        cluster = Cluster(20, random.Random(6), timeout=4)
        for _ in range(10):
            cluster.tick()
        cluster.nodes[3].alive = False
        for _ in range(20):
            cluster.tick()
        self.assertTrue(all(3 in cluster.suspects(n.id) for n in cluster.nodes if n.alive))

    def test_a_node_dead_before_its_first_heartbeat_is_still_suspected(self) -> None:
        # Regression for #55: nobody had heard from node 3, so nobody tracked it, so nobody
        # could ever suspect it, however long it stayed silent.
        cluster = Cluster(6, random.Random(1), fanout=2, timeout=3)
        cluster.nodes[3].alive = False
        for _ in range(30):
            cluster.tick()
        self.assertTrue(all(cluster.suspects(n.id) == {3} for n in cluster.nodes if n.alive))

    def test_without_loss_healthy_nodes_are_not_suspected(self) -> None:
        cluster = Cluster(20, random.Random(7), timeout=8)
        for _ in range(30):
            cluster.tick()
        self.assertTrue(all(not cluster.suspects(n.id) for n in cluster.nodes))

    def test_bad_configuration_raises(self) -> None:
        for kwargs in ({"size": 1}, {"size": 5, "fanout": 5}, {"size": 5, "loss": 1.0},
                       {"size": 5, "timeout": 0}):
            with self.assertRaises(ValueError):
                Cluster(rng=random.Random(1), **kwargs)


class ClusterInputTest(unittest.TestCase):
    def test_integer_options_reject_floats_and_booleans(self) -> None:
        for name in ("size", "fanout", "timeout"):
            for value in (1.5, True, 2.0):
                with self.subTest(name=name, value=value):
                    options = {"size": 5, "fanout": 1, "timeout": 5, name: value}
                    with self.assertRaisesRegex(ValueError, name):
                        Cluster(rng=random.Random(1), **options)

    def test_a_key_with_the_heartbeat_prefix_is_refused_before_it_is_stored(self) -> None:
        cluster = Cluster(5, random.Random(1))
        with self.assertRaisesRegex(ValueError, "hb:"):
            cluster.set(0, "hb:web-1", "up")
        self.assertEqual(cluster.nodes[0].view, {})
        cluster.set(0, "web-1", "up")  # ordinary keys and heartbeats still work together
        for _ in range(10):
            cluster.tick()
        self.assertTrue(all(node.view["web-1"] == (1, "up") for node in cluster.nodes))
        self.assertEqual(cluster.suspects(0), set())


if __name__ == "__main__":
    unittest.main()
