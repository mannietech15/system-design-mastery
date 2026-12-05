"""Demo: what happens to 10,000 keys when you add a fifth server.

SIMULATION: the "servers" are just names, and no data really moves. We compute where every key
lives before and after, and count the differences. Output is the same on every run.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections import Counter

from consistent_hashing import HashRing, modulo_node

KEYS = [f"user:{n}" for n in range(10_000)]
SERVERS = ["cache-a", "cache-b", "cache-c", "cache-d"]
NEW_SERVER = "cache-e"


def builtin_hash_in_new_process(seed: str) -> int:
    """Run hash('user:42') % 4 in a fresh Python process with a given PYTHONHASHSEED."""
    env = {**os.environ, "PYTHONHASHSEED": seed}
    code = "print(hash('user:42') % 4)"
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True,
                            text=True, check=True)
    return int(result.stdout)


def main() -> None:
    count = len(SERVERS) + 1  # servers once the new one joins
    print(f"SIMULATION: {len(KEYS):,} keys spread over {len(SERVERS)} cache servers, "
          "then one more is added")
    print()

    print("[1/3] Why not Python's built-in hash()? Same key, two processes:")
    for seed in ("1", "2"):
        print(f"      PYTHONHASHSEED={seed}: hash('user:42') % 4 = "
              f"{builtin_hash_in_new_process(seed)}")
    print("      Each process salts str hashes differently, so two app servers would disagree")
    print("      about where a key lives. This chapter uses MD5 instead: same answer everywhere.")
    print()

    total = len(KEYS)
    before = {key: modulo_node(key, SERVERS) for key in KEYS}
    after = {key: modulo_node(key, SERVERS + [NEW_SERVER]) for key in KEYS}
    naive_moved = sum(before[key] != after[key] for key in KEYS)

    ring = HashRing(vnodes_per_node=100)
    for server in SERVERS:
        ring.add_node(server)
    ring_before = {key: ring.node_for(key) for key in KEYS}
    ring.add_node(NEW_SERVER)
    ring_after = {key: ring.node_for(key) for key in KEYS}
    moved = [key for key in KEYS if ring_before[key] != ring_after[key]]
    moved_to_new = sum(ring_after[key] == NEW_SERVER for key in moved)

    print(f"[2/3] Add server number {count}. How many keys now live somewhere else?")
    print(f"      {'method':<24}{'keys moved':>12}{'share':>9}")
    print(f"      {'hash(key) % N':<24}{naive_moved:>12,}{naive_moved / total:>9.1%}")
    print(f"      {'hash ring, 100 vnodes':<24}{len(moved):>12,}{len(moved) / total:>9.1%}")
    print(f"      The ideal is 1/{count} = {1 / count:.0%}. Of the ring's moved keys, "
          f"{moved_to_new:,} went to the new server")
    print(f"      and {len(moved) - moved_to_new} moved between old servers.")
    print()

    print(f"[3/3] Why virtual nodes? Keys per server ({count} servers, ideal "
          f"{total // count:,} each):")
    print(f"      {'vnodes/server':<16}{'fewest':>8}{'most':>8}{'most / ideal':>14}")
    worst = {}
    for vnodes in (1, 10, 100, 1000):
        sized = HashRing(vnodes_per_node=vnodes)
        for server in SERVERS + [NEW_SERVER]:
            sized.add_node(server)
        counts = Counter(sized.node_for(key) for key in KEYS)
        worst[vnodes] = max(counts.values()) / (total / count)
        print(f"      {vnodes:<16}{min(counts.values()):>8,}{max(counts.values()):>8,}"
              f"{worst[vnodes]:>13.2f}x")
    print()
    print(f"RESULT: adding a server moved {naive_moved / total:.0%} of keys with hash % N and "
          f"{len(moved) / total:.0%} with a hash ring.")
    print(f"        With 1 point per server the busiest server got {worst[1]:.2f}x its fair "
          f"share; with 100, {worst[100]:.2f}x.")


if __name__ == "__main__":
    main()
