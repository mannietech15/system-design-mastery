"""Chaos: clients read and write while nodes crash and the network splits.

SIMULATION, like the store it attacks: crashes and partitions are chapter 10's simulated
ones, and every choice comes from one seeded random generator, so a seed replays exactly.
This plays the part Jepsen plays for real databases: run a workload, inject faults, record
every operation, then hand the history to a checker that knows nothing about the store.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from kv_store import KVStore, RaftCluster


@dataclass
class ChaosReport:
    store: KVStore
    crashes: int = 0
    partitions: int = 0


def run_chaos(seed: int, local_reads: bool = False, dedupe: bool = True, shards: int = 3,
              replicas: int = 3, clients: int = 6, keys: int = 4, chaos_ms: float = 3_000,
              fault_chance: float = 0.05) -> ChaosReport:
    """Clients read and write while nodes crash and the network splits; then a calm stretch."""
    rng = random.Random(seed)
    report = ChaosReport(KVStore(shards, replicas, seed, local_reads, dedupe))
    store, waiting, writes = report.store, {}, 0  # waiting: each client's one open request
    while store.now < chaos_ms:
        if rng.random() < fault_chance:
            _fault(store.groups[rng.choice(sorted(store.groups))], rng, report)
        for client in range(clients):
            if waiting.get(client) not in store.pending and rng.random() < 0.3:
                key = f"k{rng.randrange(keys)}"
                kind = rng.choice(("get", "get", "set", "append"))
                writes += kind != "get"  # every text is unique: a read names what it saw
                text = None if kind == "get" else f"{writes},"
                waiting[client] = store.start(client, kind, key, text)
        store.tick()
    for group in store.groups.values():  # calm: every node back, network whole again
        group.heal()
        _restart_crashed(group)
    while store.pending:  # every request now either gets its answer or gives up
        store.tick()
    return report


def _restart_crashed(group: RaftCluster) -> None:
    for node in group.nodes:
        if not node.alive:
            group.restart(node.id)  # with its log, term and vote: Raft keeps them on disk


def _fault(group: RaftCluster, rng: random.Random, report: ChaosReport) -> None:
    action = rng.choice(("crash", "restart", "partition", "heal"))
    if action == "crash":
        node = rng.choice(group.nodes)
        report.crashes += node.alive
        node.alive = False
    elif action == "restart":
        _restart_crashed(group)
    elif action == "partition":
        group.partition({rng.randrange(len(group.nodes))})  # cut one node off from the rest
        report.partitions += 1
    else:
        group.heal()
