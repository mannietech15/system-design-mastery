"""Raft log replication: make a cluster agree on one ordered list of commands.

Chapter 10 elected a leader. That alone doesn't keep data safe: the leader must copy every
write to the others, decide when a write is *committed* (safe to tell the client "done"), and a
new leader must never lose a committed write. Raft does this with a replicated *log*: every
node keeps the same list of commands in the same order, and applies them to its own copy of
the data. Same commands, same order, same result everywhere.

Reading order:
    1. Entry, RaftCluster    - each node's log; extends chapter 10's Cluster by importing it.
    2. _grants_vote          - chapter 10's vote, plus Raft's rule: only vote for a candidate
                               whose log is at least as up to date as yours.
    3. _send_heartbeats      - heartbeats now carry log entries (AppendEntries).
    4. _advance_commit       - an entry is committed once a majority stores it.

Terms used below:
    index      - position in the log, counting from 1.
    committed  - stored on a majority. Raft guarantees a committed entry is never lost or
                 changed, even if leaders crash.
    applied    - executed on a node's own copy of the data, strictly in log order.
"""

from __future__ import annotations

import random
import sys
from dataclasses import dataclass, field
from pathlib import Path

# Reuse chapter 10's election by importing it, not copying it.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "10-leader-election"))
from leader_election import Cluster, Node, Role  # noqa: E402


@dataclass(frozen=True)
class Entry:
    term: int  # the leader's term when it received this command
    command: str


@dataclass
class LeaderState:
    next_index: dict[int, int] = field(default_factory=dict)  # next entry to send each follower
    match_index: dict[int, int] = field(default_factory=dict)  # highest entry known stored there


class RaftCluster(Cluster):
    def __init__(self, size: int, rng: random.Random, check_log_on_vote: bool = True) -> None:
        super().__init__(size, rng)
        self.logs: dict[int, list[Entry]] = {n.id: [] for n in self.nodes}
        self.commit_index = {n.id: 0 for n in self.nodes}  # entries 1..commit_index committed
        self.applied: dict[int, list[str]] = {n.id: [] for n in self.nodes}
        self.check_log_on_vote = check_log_on_vote  # False only to show why the rule exists
        self._leading: dict[int, LeaderState] = {}

    # ---- clients ----

    def propose(self, leader_id: int, command: str) -> int | None:
        """Append a command at a node that believes it's leader. Returns its index, or None.

        Appending is NOT committing: the client must wait until commit_index reaches it.
        """
        leader = self.nodes[leader_id]
        if not leader.alive or leader.role is not Role.LEADER:
            return None
        self.logs[leader_id].append(Entry(leader.term, command))
        self._leading[leader_id].match_index[leader_id] = len(self.logs[leader_id])
        return len(self.logs[leader_id])

    # ---- election, with Raft's log check ----

    def _up_to_date(self, candidate: Node, voter: Node) -> bool:
        # Compare last entries: a later term wins; same term, the longer log wins.
        def last(log: list[Entry]) -> tuple[int, int]:
            return (log[-1].term if log else 0, len(log))
        return last(self.logs[candidate.id]) >= last(self.logs[voter.id])

    def _grants_vote(self, voter: Node, candidate: Node) -> bool:
        # Chapter 10's one-vote-per-term rule, plus: never elect someone missing entries you
        # have. Committed entries are on a majority, so every winner must have them.
        log_ok = not self.check_log_on_vote or self._up_to_date(candidate, voter)
        return super()._grants_vote(voter, candidate) and log_ok

    def _become_leader(self, node: Node) -> None:
        # Start optimistic (every follower is assumed up to date) and back off on mismatch.
        size = len(self.logs[node.id])
        self._leading[node.id] = LeaderState({n.id: size + 1 for n in self.nodes},
                                             {n.id: 0 for n in self.nodes})
        self._leading[node.id].match_index[node.id] = size
        super()._become_leader(node)  # chapter 10: become leader and announce it

    # ---- replication ----

    def _send_heartbeats(self, leader: Node) -> None:
        super()._send_heartbeats(leader)  # chapter 10: terms, stepping down, timers
        if leader.role is not Role.LEADER:
            return
        state = self._leading[leader.id]
        for follower in self.nodes:
            if follower is not leader and self._reachable(leader, follower):
                self._append_entries(leader, follower, state)
        self._advance_commit(leader, state)

    def _append_entries(self, leader: Node, follower: Node, state: LeaderState) -> None:
        log, theirs = self.logs[leader.id], self.logs[follower.id]
        # Consistency check: the follower must hold the entry just before the new ones, with
        # the same term. If not, back up one entry and try again until the logs agree.
        while True:
            previous = state.next_index[follower.id] - 1
            if previous == 0 or (previous <= len(theirs)
                                 and theirs[previous - 1].term == log[previous - 1].term):
                break
            state.next_index[follower.id] = previous
        # From the agreement point on, the leader's log wins: conflicting entries are replaced.
        self.logs[follower.id] = theirs[:previous] + log[previous:]
        state.match_index[follower.id] = len(log)
        state.next_index[follower.id] = len(log) + 1
        known = min(self.commit_index[leader.id], len(log))
        self.commit_index[follower.id] = max(self.commit_index[follower.id], known)
        self._apply(follower.id)

    def _advance_commit(self, leader: Node, state: LeaderState) -> None:
        log = self.logs[leader.id]
        for index in range(len(log), self.commit_index[leader.id], -1):
            # Only entries from the leader's own term are committed by counting copies; older
            # ones become committed along with them (Raft paper, section 5.4.2).
            if log[index - 1].term != leader.term:
                break
            copies = sum(1 for n in self.nodes if state.match_index.get(n.id, 0) >= index)
            if copies > len(self.nodes) // 2:
                self.commit_index[leader.id] = index
                break
        self._apply(leader.id)

    def _apply(self, node_id: int) -> None:
        done = self.applied[node_id]
        for entry in self.logs[node_id][len(done):self.commit_index[node_id]]:
            done.append(entry.command)


def safety_violations(cluster: RaftCluster) -> int:
    """Pairs of nodes that applied DIFFERENT commands at the same position. Must always be 0."""
    applied = list(cluster.applied.values())
    return sum(1 for i, a in enumerate(applied) for b in applied[i + 1:]
               if any(x != y for x, y in zip(a, b)))
