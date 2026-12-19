"""Leader election the way Raft does it: terms, randomized timeouts, majority votes.

Many systems need exactly one node in charge (to order writes, assign work, own a lock). If it
dies, the others must notice and agree on a replacement, without two nodes both believing
they're in charge for long, and without a human.

Reading order:
    1. Role, Node  - each node's state: role, term, who it voted for, when it gives up waiting.
    2. Cluster     - an in-memory network with partitions, and a `tick` that advances time.

Terms used below:
    term              - an election round number. It only goes up. A node that sees a higher
                        term than its own knows its information is stale and steps down.
    heartbeat         - "I'm still the leader", sent regularly to everyone.
    election timeout  - how long a follower waits without a heartbeat before starting an
                        election. Randomized per node, so they rarely all start at once.
    majority          - more than half of ALL nodes (3 of 5), reachable or not. Two groups can
                        never both have a majority, so two leaders can't win the same term.

This chapter covers only the election. Replicating data through the leader is chapter 18.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from enum import Enum


class Role(Enum):
    FOLLOWER = "follower"
    CANDIDATE = "candidate"
    LEADER = "leader"


@dataclass
class Node:
    id: int
    role: Role = Role.FOLLOWER
    term: int = 0
    voted_for: int | None = None
    election_deadline: float = 0.0  # ms; when to give up on the leader
    alive: bool = True


class Cluster:
    def __init__(self, size: int, rng: random.Random,
                 timeout_ms: tuple[float, float] = (150, 300), heartbeat_ms: float = 50) -> None:
        if isinstance(size, bool) or not isinstance(size, int) or size < 1:
            raise ValueError(f"size must be an int >= 1, got {size!r}")
        low, high = timeout_ms
        if not all(math.isfinite(v) for v in (low, high, heartbeat_ms)):
            raise ValueError("timeouts and heartbeat must be finite")
        if not 0 < low <= high or heartbeat_ms <= 0 or heartbeat_ms >= low:
            raise ValueError("need 0 < timeout_min <= timeout_max and 0 < heartbeat < timeout_min")
        self.nodes = [Node(i) for i in range(size)]
        self.now = 0.0
        self._rng = rng
        self._timeout_ms = timeout_ms
        self._heartbeat_ms = heartbeat_ms
        self._next_heartbeat = 0.0
        self._group = {node.id: 0 for node in self.nodes}  # same number = can talk
        for node in self.nodes:
            self._reset_timer(node)

    # ---- the network ----

    def partition(self, *groups: set[int]) -> None:
        """Describe the whole network, replacing any earlier partition: each listed group can only
        talk inside itself, and every node not listed shares one "everyone else" group."""
        listed = [node_id for group in groups for node_id in group]
        if len(listed) != len(set(listed)) or not set(listed) <= set(self._group):
            raise ValueError(f"list each known node at most once, got {groups}")
        self.heal()  # group 0 is "everyone else"; the listed groups get 1, 2, 3...
        for number, group in enumerate(groups, start=1):
            for node_id in group:
                self._group[node_id] = number

    def heal(self) -> None:
        self._group = {node.id: 0 for node in self.nodes}

    def _reachable(self, a: Node, b: Node) -> bool:
        return a.alive and b.alive and self._group[a.id] == self._group[b.id]

    def restart(self, node_id: int) -> None:
        """Bring a crashed node back. It keeps its term and vote, which Raft stores on disk: a
        node that forgot its vote could vote twice in one term and elect two leaders."""
        node = self.nodes[node_id]
        node.alive = True
        node.role = Role.FOLLOWER  # whatever it was before the crash, it must ask again
        self._reset_timer(node)  # the old deadline has passed: it would unseat a healthy leader

    # ---- the protocol ----

    def _reset_timer(self, node: Node) -> None:
        node.election_deadline = self.now + self._rng.uniform(*self._timeout_ms)

    def _see_term(self, node: Node, term: int) -> None:
        # Seeing a higher term means our own information is stale: step down and follow.
        if term > node.term:
            node.term, node.role, node.voted_for = term, Role.FOLLOWER, None

    def _send_heartbeats(self, leader: Node) -> None:
        for other in self.nodes:
            if other is leader or not self._reachable(leader, other):
                continue
            if other.term > leader.term:
                self._see_term(leader, other.term)  # a newer leader exists: step down
                return
            self._see_term(other, leader.term)
            other.role = Role.FOLLOWER
            self._reset_timer(other)

    def _request_votes(self, candidate: Node) -> None:
        votes = 1  # it voted for itself
        for other in self.nodes:
            if other is candidate or not self._reachable(candidate, other):
                continue
            if other.term > candidate.term:
                self._see_term(candidate, other.term)  # a newer term exists: stop campaigning
                return
            self._see_term(other, candidate.term)
            if self._grants_vote(other, candidate):
                other.voted_for = candidate.id
                self._reset_timer(other)
                votes += 1
        if candidate.role is Role.CANDIDATE and votes > len(self.nodes) // 2:
            self._become_leader(candidate)

    def _grants_vote(self, voter: Node, candidate: Node) -> bool:
        # One vote per term, first come first served: that's what makes "majority" unique.
        return voter.term == candidate.term and voter.voted_for in (None, candidate.id)

    def _become_leader(self, node: Node) -> None:
        node.role = Role.LEADER
        self._send_heartbeats(node)  # announce at once, before anyone else times out

    def tick(self, step_ms: float = 10) -> None:
        if isinstance(step_ms, bool) or not math.isfinite(step_ms) or step_ms < 0:
            raise ValueError(f"step_ms must be a finite number >= 0, got {step_ms!r}")
        self.now += step_ms
        if self.now >= self._next_heartbeat:
            for leader in self.nodes:
                # An earlier heartbeat in this tick may already have demoted this node.
                if leader.alive and leader.role is Role.LEADER:
                    self._send_heartbeats(leader)
            self._next_heartbeat = self.now + self._heartbeat_ms
        # Everyone whose timer ran out becomes a candidate *at the same moment*, before any
        # votes are counted. That's what lets identical timeouts cause split votes.
        timed_out = [n for n in self.nodes
                     if n.alive and n.role is not Role.LEADER and self.now >= n.election_deadline]
        for node in timed_out:
            node.term += 1
            node.role, node.voted_for = Role.CANDIDATE, node.id
            self._reset_timer(node)
        for node in timed_out:
            if node.role is Role.CANDIDATE:
                self._request_votes(node)

    def leaders(self) -> list[tuple[int, int]]:
        """(node id, term) of every live node that currently believes it is leader."""
        return [(n.id, n.term) for n in self.nodes if n.alive and n.role is Role.LEADER]

    def run_until_leader(self, limit_ms: float) -> float | None:
        """Tick until some live node is leader; the time taken, or None if limit_ms passes."""
        start = self.now
        while self.now - start < limit_ms:
            self.tick()
            if self.leaders():
                return self.now - start
        return None
