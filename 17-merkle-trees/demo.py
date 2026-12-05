"""Demo: find 3 differences between two 100,000-key replicas, prove membership, and see
why leaves and nodes must be hashed differently.

SIMULATION: two in-memory replicas of a key-value store; keys and values are generated.
Output is the same on every run.
"""

from __future__ import annotations

import hashlib

from merkle_tree import MerkleTree, root_without_domain_separation, verify

KEYS = 100_000
BUCKETS = 1024  # each leaf covers one range of keys, the way Cassandra and Dynamo split data


def bucket_of(key: str) -> int:
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:4], "big") % BUCKETS


def leaves_for(replica: dict[str, str]) -> tuple[list[bytes], list[list[str]]]:
    """One leaf per bucket: the bucket's keys and values, sorted, as bytes."""
    buckets: list[list[str]] = [[] for _ in range(BUCKETS)]
    for key in replica:
        buckets[bucket_of(key)].append(key)
    leaves = ["\n".join(f"{k}={replica[k]}" for k in sorted(b)).encode() for b in buckets]
    return leaves, buckets


def main() -> None:
    print("SIMULATION: two in-memory replicas of a key-value store with generated data")
    print()
    replica_a = {f"user:{n}": f"v{n}" for n in range(KEYS)}
    replica_b = dict(replica_a)
    replica_b["user:4242"] = "stale"  # a write B missed
    replica_b["user:77"] = "stale"
    del replica_b["user:90001"]  # a key B never received
    leaves_a, buckets_a = leaves_for(replica_a)
    leaves_b, _ = leaves_for(replica_b)
    tree_a, tree_b = MerkleTree(leaves_a), MerkleTree(leaves_b)

    print(f"[1/3] Replicas A and B hold {KEYS:,} keys in {BUCKETS:,} key ranges. Do they match?")
    print(f"      roots: A {tree_a.root.hex()[:16]}...  B {tree_b.root.hex()[:16]}... "
          f"equal: {tree_a.root == tree_b.root}")
    ranges = tree_a.diff(tree_b)
    keys_checked = sum(len(buckets_a[r]) for r in ranges)
    wrong = sorted(k for r in ranges for k in buckets_a[r] if replica_a[k] != replica_b.get(k))
    print(f"      walking down only where hashes differ: {tree_a.comparisons} hash comparisons "
          f"found {len(ranges)} bad ranges")
    print(f"      then comparing just those ranges' {keys_checked:,} keys found: "
          f"{', '.join(wrong)}")
    print(f"      (comparing every key directly would mean sending {KEYS:,} key hashes)")
    print()

    index = min(500, BUCKETS - 1)  # any leaf works; 500 when there are that many
    proof = tree_a.proof(index)
    print(f"[2/3] Prove range {index} is part of A, to someone who knows only A's root")
    print(f"      proof: {len(proof)} hashes ({len(proof) * 32} bytes) for {BUCKETS:,} leaves")
    genuine = verify(leaves_a[index], index, BUCKETS, proof, tree_a.root)
    tampered = verify(leaves_a[index] + b"!", index, BUCKETS, proof, tree_a.root)
    print(f"      genuine leaf verifies: {genuine}")
    print(f"      tampered leaf verifies: {tampered}")
    print()

    first, second = b"alice=10", b"bob=20"
    honest = [first, second]
    forged = [hashlib.sha256(first).digest() + hashlib.sha256(second).digest()]
    print("[3/3] Two different datasets: ['alice=10', 'bob=20'] and one 64-byte leaf made of")
    print("      their two hashes glued together. Do their roots collide?")
    print(f"      same hash rule for leaves and nodes: "
          f"{root_without_domain_separation(honest) == root_without_domain_separation(forged)}")
    print(f"      0x00 / 0x01 prefixes (RFC 6962):     "
          f"{MerkleTree(honest).root == MerkleTree(forged).root}")
    print()
    print(f"RESULT: {tree_a.comparisons} hash comparisons located all {len(wrong)} differences "
          f"among {KEYS:,} keys; a {len(proof)}-hash proof")
    print("        verified membership; and without separate leaf and node hashing, a forged")
    print("        dataset produced the same root as the real one.")


if __name__ == "__main__":
    main()
