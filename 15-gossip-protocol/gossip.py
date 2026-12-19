"""Gossip: spread information through a cluster by having random pairs of nodes chat.

With hundreds or thousands of nodes, you can't have one node tell everyone everything (it
becomes a bottleneck and a single point of failure), and you can't have everyone tell everyone
(N x N messages). In *gossip*, every node periodically picks a few random peers and swaps what
it knows. Like a rumour, news reaches everyone in a number of rounds that grows with the
*logarithm* of the cluster size, while each node sends only a few messages per round.

Reading order:
    1. Node     - a versioned key/value view of the world, and how to merge another view.
    2. Cluster  - rounds of random exchanges, message loss, crashes, and heartbeats that let
                  nodes notice which peers have died.

Terms used below:
    round      - one period in which every live node gossips once.
    fanout     - how many random peers each node contacts per round.
    version    - each key carries a number; when two views disagree, the higher version wins
                 (a tie goes to the larger value, so every node picks the same one).
    heartbeat  - a counter each node increments every round. If a peer's heartbeat stops
                 rising for `timeout` rounds, that peer is suspected dead.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field


@dataclass
class Node:
    id: int
    alive: bool = True
    view: dict[str, tuple[int, str]] = field(default_factory=dict)  # key -> (version, value)
    last_heard: dict[int, int] = field(default_factory=dict)  # peer -> round its heartbeat rose

    def merge(self, other: dict[str, tuple[int, str]], now: int) -> None:
        for key, (version, value) in other.items():
            # Higher version wins. Two writers can pick the same version, so a tie needs a rule
            # too, and every node must apply the same one: comparing (version, value) tuples
            # makes the larger value win everywhere, whatever order the copies arrived in.
            if (version, value) > self.view.get(key, (-1, "")):
                self.view[key] = (version, value)
                if key.startswith("hb:"):
                    self.last_heard[int(key[3:])] = now  # proof that peer was alive recently


class Cluster:
    def __init__(self, size: int, rng: random.Random, fanout: int = 1, loss: float = 0.0,
                 timeout: int = 5, heartbeats: bool = True) -> None:
        for name, value in (("size", size), ("fanout", fanout), ("timeout", timeout)):
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError(f"{name} must be a whole number, got {value!r}")
        if size < 2 or not 1 <= fanout < size or not 0 <= loss < 1 or timeout < 1:
            raise ValueError("need size >= 2, 1 <= fanout < size, 0 <= loss < 1, timeout >= 1")
        self.nodes = [Node(i) for i in range(size)]
        self.fanout = fanout
        self.loss = loss
        self.timeout = timeout
        self.heartbeats = heartbeats  # off when we only want to time how fast one rumour spreads
        self.round = 0
        self._rng = rng
        self.messages = 0

    def set(self, node_id: int, key: str, value: str) -> None:
        """A node learns something new: store it with a version higher than any it has seen."""
        if key.startswith("hb:"):  # merge reads every such key as a heartbeat with a node id
            raise ValueError(f"key {key!r} uses the prefix 'hb:', which is kept for heartbeats")
        node = self.nodes[node_id]
        node.view[key] = (node.view.get(key, (0, ""))[0] + 1, value)

    def _exchange(self, sender: Node, receiver: Node,
                  start: dict[int, dict[str, tuple[int, str]]]) -> None:
        # Push-pull: each side sends its view, so news travels in both directions at once.
        # Views are taken from the START of the round: news learned this round can't hop
        # onward until the next one.
        for source, target in ((sender, receiver), (receiver, sender)):
            self.messages += 1
            if self._rng.random() < self.loss:
                return  # lost. If it was the request, the peer never knew to send a reply.
            target.merge(start[source.id], self.round)

    def tick(self) -> None:
        self.round += 1
        live = [node for node in self.nodes if node.alive]
        if self.heartbeats:
            for node in live:
                beat = node.view.get(f"hb:{node.id}", (0, ""))[0] + 1
                node.view[f"hb:{node.id}"] = (beat, "")  # "I'm alive", one count higher
        start = {node.id: dict(node.view) for node in live}
        for node in live:
            # Random peers, not a fixed ring: no single crash can cut the information flow.
            for index in self._random_peers(node.id):
                peer = self.nodes[index]
                if peer.alive:  # a dead peer just doesn't answer
                    self._exchange(node, peer, start)

    def _random_peers(self, node_id: int) -> list[int]:
        # Pick `fanout` distinct indexes from everyone except ourselves, without building a list
        # of all other nodes (that would make each round cost size x size).
        picks = self._rng.sample(range(len(self.nodes) - 1), self.fanout)
        return [index + 1 if index >= node_id else index for index in picks]

    def knows(self, key: str, value: str) -> int:
        """How many live nodes hold `key` = `value`."""
        return sum(1 for n in self.nodes if n.alive and key in n.view and n.view[key][1] == value)

    def rounds_until_all_know(self, key: str, value: str, limit: int = 100) -> int | None:
        target = sum(1 for n in self.nodes if n.alive)
        for elapsed in range(limit + 1):
            if self.knows(key, value) == target:
                return elapsed
            self.tick()
        return None

    def suspects(self, observer: int) -> set[int]:
        """Peers whose heartbeat `observer` hasn't seen rise for more than `timeout` rounds."""
        node = self.nodes[observer]
        # Every node knows the membership, so a peer it has never heard from counts as heard at
        # round 0: one that died before its first heartbeat reached anyone is still suspected.
        # Defaulting here, not filling last_heard up front, avoids a size x size table.
        return {peer.id for peer in self.nodes if peer.id != observer
                and self.round - node.last_heard.get(peer.id, 0) > self.timeout}
