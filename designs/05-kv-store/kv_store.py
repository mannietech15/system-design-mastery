"""Design a distributed key-value store, then try to break it and check every answer it gave.

SIMULATION: nodes are objects, the network is chapter 10's simulated one (nodes can crash and
be cut off from each other), and time is a number the caller moves forward. A crashed node
keeps its Raft log, as if it were on disk; chapter 11 shows the disk half for real. What's
real is the logic, and three chapters are imported unchanged:

    route:    key -> shard, with consistent hashing (chapter 03)
    agree:    each shard is a Raft group (chapter 18): every replica applies one ordered log
    dedupe:   a retried request applies once, whatever the network did (chapter 13)
    check:    every answer the clients saw goes to linearizability.py, which must find ONE
              order of operations that a plain dict would agree with

Terms used below:
    replica   - one node's copy of the data, built only by applying the log, in order.
    ack       - telling the client "done". Only for a request the log has committed.
"""

from __future__ import annotations

import json
import random
import sys
from dataclasses import dataclass
from pathlib import Path

# Import the chapters, never copy them. Their folders aren't packages (names start with
# digits), so each one goes on the import path. parents[2] is the repo root.
REPO = Path(__file__).resolve().parents[2]
for chapter in ("03-consistent-hashing", "13-idempotency-and-retries", "18-raft-consensus"):
    sys.path.insert(0, str(REPO / chapter))
from consistent_hashing import HashRing  # noqa: E402
from idempotency import IdempotencyStore  # noqa: E402
from raft import RaftCluster  # noqa: E402  (chaos.py imports it from here)

from linearizability import Op  # noqa: E402

RETRY_MS = 300  # no answer this long after sending: send the same request again
GIVE_UP_MS = 2_000  # the client stops waiting; the request may still happen later
DEDUPE_WINDOW = 1_000_000  # log entries a request id is remembered for


class Replica:
    """One node's data. A pure function of the log: same entries in, same data out."""

    def __init__(self, dedupe: bool = True) -> None:
        self.data: dict[str, str] = {}
        self.dedupe = dedupe  # False: the second bug the demo catches (double appends)
        self.results: dict[str, str | None] = {}  # request id -> its answer, for the client
        self.applied = 0
        # The dedupe clock is the log position, not the wall clock. Replicas apply at different
        # moments, so a wall clock would expire ids at different entries and they'd diverge.
        self.sessions = IdempotencyStore(DEDUPE_WINDOW, clock=lambda: float(self.applied))

    def catch_up(self, commands: list[str]) -> None:
        for command in commands[self.applied:]:
            self.applied += 1
            request = json.loads(command)
            if not self.dedupe:
                self.results[request["id"]] = self._execute(request)
                continue
            params = {name: request[name] for name in ("op", "key", "value")}
            self.results[request["id"]] = self.sessions.handle(
                request["id"], params, lambda: self._execute(request))

    def _execute(self, request: dict[str, str]) -> str | None:
        if request["op"] == "set":
            self.data[request["key"]] = request["value"]
            return None
        if request["op"] == "append":  # NOT safe to repeat: twice would add the text twice
            self.data[request["key"]] = self.data.get(request["key"], "") + request["value"]
            return None
        return self.data.get(request["key"])


@dataclass
class Request:
    id: str
    shard: str  # looked up once: the ring doesn't change during a run
    client: int
    kind: str
    key: str
    value: str | None
    invoked: int  # event number, for the checker
    give_up_at: float
    node: int | None = None  # where it was last sent ...
    index: int = 0  # ... the log position it got there ...
    term: int = 0  # ... and that leader's term, to recognise it later
    sent_at: float = 0.0


class KVStore:
    def __init__(self, shards: int, replicas: int, seed: int, local_reads: bool = False,
                 dedupe: bool = True) -> None:
        for name, count in (("shards", shards), ("replicas", replicas)):
            if not isinstance(count, int) or isinstance(count, bool) or count < 1:
                raise ValueError(f"{name} must be a whole number >= 1, got {count}")
        self.ring = HashRing()
        self.groups: dict[str, RaftCluster] = {}
        self.replicas: dict[str, list[Replica]] = {}
        for number in range(shards):
            name = f"shard-{number}"
            self.ring.add_node(name)
            self.groups[name] = RaftCluster(replicas, random.Random(seed * 1_000 + number))
            self.replicas[name] = [Replica(dedupe) for _ in range(replicas)]
        self.local_reads = local_reads  # True: the bug the demo catches (stale reads)
        self.now = 0.0
        self.history: list[Op] = []  # every finished operation, answered or not
        self.pending: dict[str, Request] = {}
        self.retries = 0  # requests sent again: no answer in time, or overwritten
        self._events = 0
        self._ids = 0
        self._rng = random.Random(seed)  # which leader a client happens to reach

    def _event(self) -> int:
        self._events += 1
        return self._events

    def start(self, client: int, kind: str, key: str, value: str | None = None) -> str:
        """Invoke get, set or append; returns a request id. It's answered once it leaves
        `pending`."""
        if kind not in ("get", "set", "append") or (kind == "get") != (value is None):
            raise ValueError(f"need get(key), or set/append(key, text); got {kind} {key} {value}")
        if kind in ("set", "append") and not isinstance(value, str):
            raise ValueError(f"value for {kind} must be text, got {value!r}")
        self._ids += 1
        request = Request(f"c{client}-{self._ids}", self.ring.node_for(key), client, kind, key,
                          value, self._event(), self.now + GIVE_UP_MS)
        self.pending[request.id] = request
        self._send(request)
        return request.id

    def _send(self, request: Request) -> None:
        shard = request.shard
        group = self.groups[shard]
        leaders = [node for node, _ in group.leaders()]  # a cut-off old leader still counts
        if not leaders:
            request.node = None  # no one to ask yet: try again next tick
            return
        node = self._rng.choice(leaders)
        if request.kind == "get" and self.local_reads:
            # THE BUG: answer from this node's own copy. A leader cut off by a partition still
            # believes it's leader, and its copy misses every write the majority made since.
            self._finish(request, self.replicas[shard][node].data.get(request.key))
            return
        command = json.dumps({"id": request.id, "op": request.kind, "key": request.key,
                              "value": request.value}, sort_keys=True)
        self.retries += request.index > 0  # it was proposed before: this is a retry
        request.index = group.propose(node, command) or 0
        request.node, request.term = node, group.nodes[node].term
        request.sent_at = self.now

    def tick(self, step_ms: float = 10) -> None:
        self.now += step_ms
        for shard, group in self.groups.items():
            group.tick(step_ms)
            for node, replica in enumerate(self.replicas[shard]):
                replica.catch_up(group.applied[node])
        for request in list(self.pending.values()):
            self._poll(request)

    def _poll(self, request: Request) -> None:
        shard = request.shard
        group = self.groups[shard]
        if request.node is not None and group.commit_index[request.node] >= request.index > 0:
            # Committed at our index is not enough: a new leader may have put a DIFFERENT
            # entry there. Same index and same term means it is our entry (Raft's log matching).
            if group.logs[request.node][request.index - 1].term == request.term:
                self._finish(request, self.replicas[shard][request.node].results[request.id])
                return
            request.node = None  # overwritten: send again
        if self.now >= request.give_up_at:
            del self.pending[request.id]  # no answer: the checker must allow both outcomes
            self.history.append(Op(request.client, request.kind, request.key, request.value,
                                   request.invoked, None))
        elif request.node is None or self.now - request.sent_at >= RETRY_MS:
            self._send(request)  # the same id: if the first copy also commits, dedupe drops it

    def _finish(self, request: Request, answer: str | None) -> None:
        del self.pending[request.id]
        value = answer if request.kind == "get" else request.value
        self.history.append(Op(request.client, request.kind, request.key, value,
                               request.invoked, self._event()))

