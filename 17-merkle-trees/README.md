# 17 · Merkle Trees

> Summarise a whole dataset in one hash, find exactly what differs between two copies by exchanging a few dozen hashes, and prove membership with a handful.

![The diff path and the inclusion proof in an 8-leaf tree](../assets/17-merkle-trees.svg)

## The problem

You store every key on three replicas. Over weeks, they drift: a write reached two replicas but not the third, or a node was down during a delete. You need to find and fix the differences, a process called **anti-entropy repair**, without shipping 100 million keys across the network to compare them.

A related problem: a server publishes a log of, say, every TLS certificate it has issued. You want to check that *your* certificate is in that log without downloading all of it, and without trusting the server's word.

## How it works

**Build the tree.** Split the data into leaves (here, ranges of keys). Hash each leaf. Then hash pairs of hashes, then pairs of those, up to a single **root hash**. Changing any byte of any leaf changes its hash, which changes its parent's hash, all the way to the root.

**Compare two replicas.** Exchange root hashes. Equal means the data is identical, done. Different means comparing the two children: any child whose hash matches is identical *underneath*, so you skip that whole subtree. Descend only into children that differ. With 1,024 leaves and one difference, that's about 2 comparisons per level, roughly 20 hashes instead of 1,024 leaves or 100,000 keys.

**Prove membership.** To show a leaf is in the tree, give the **sibling hashes** along its path to the root: 10 of them for 1,024 leaves. Anyone holding only the root can recompute up the path and check that they arrive at the same root. That's an **inclusion proof**, and it needs no other data.

**Hash leaves and nodes differently.** If leaves and inner nodes use the same hash rule, an inner node (which is just two hashes glued together, 64 bytes) looks exactly like a leaf whose data happens to be those 64 bytes. Then two different datasets have the same root, and a proof could be forged. RFC 6962 prefixes leaf data with `0x00` and node data with `0x01` (**domain separation**), so the two can never be confused.

## The code

All in [merkle_tree.py](merkle_tree.py):

- [`leaf_hash` and `node_hash`](merkle_tree.py#L27-L32): the two prefixes.
- [`_split`](merkle_tree.py#L35-L40): where a range divides. RFC 6962 splits at the largest power of two smaller than the count, which defines one tree shape for *any* number of leaves without duplicating the odd one out.
- [`_hash`](merkle_tree.py#L51-L60): the hash of any range of leaves, memoised so each range is computed once.
- [`diff`](merkle_tree.py#L66-L85): descend only into unequal subtrees, counting comparisons.
- [`proof`](merkle_tree.py#L87-L105) and [`verify`](merkle_tree.py#L108-L129): build and check an inclusion proof. `verify` needs only the leaf, its position, the leaf count, the proof and the root. It rejects a position outside the tree and a proof with missing or extra hashes, because either one would otherwise let a proof pass for the wrong leaf.
- [`root_without_domain_separation`](merkle_tree.py#L132-L144): the bug, kept on purpose so the demo can show the collision.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: two in-memory replicas with generated keys. Real output:

![Animated recording of python demo.py](../assets/demos/17-merkle-trees.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: two in-memory replicas of a key-value store with generated data

[1/3] Replicas A and B hold 100,000 keys in 1,024 key ranges. Do they match?
      roots: A aafdb5c031f861ee...  B 6d5bf7f0ddff2226... equal: False
      walking down only where hashes differ: 47 hash comparisons found 3 bad ranges
      then comparing just those ranges' 305 keys found: user:4242, user:77, user:90001
      (comparing every key directly would mean sending 100,000 key hashes)

[2/3] Prove range 500 is part of A, to someone who knows only A's root
      proof: 10 hashes (320 bytes) for 1,024 leaves
      genuine leaf verifies: True
      tampered leaf verifies: False

[3/3] Two different datasets: ['alice=10', 'bob=20'] and one 64-byte leaf made of
      their two hashes glued together. Do their roots collide?
      same hash rule for leaves and nodes: True
      0x00 / 0x01 prefixes (RFC 6962):     False

RESULT: 47 hash comparisons located all 3 differences among 100,000 keys; a 10-hash proof
        verified membership; and without separate leaf and node hashing, a forged
        dataset produced the same root as the real one.
```
<!-- demo-output:end -->

What to notice:

- **47 hash comparisons** located the 3 bad key ranges out of 1,024. Only those ranges' 305 keys then needed comparing, and that pinpointed all 3 differences: two stale values and one missing key.
- **A 320-byte proof** (10 hashes) verified that range 500 is part of replica A, and a single changed byte made it fail.
- **The collision is real.** With one hash rule for everything, the dataset `['alice=10', 'bob=20']` and a *different* dataset with one 64-byte leaf produced the same root. With RFC 6962's prefixes, they don't.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`BUCKETS = 16`**: only 16 key ranges instead of 1,024. Fewer hash comparisons, but what does that cost?
   <details><summary>Answer</summary>

   <!-- predict: BUCKETS = 1024 => BUCKETS = 16 -->
   ```text
   walking down only where hashes differ: 19 hash comparisons found 3 bad ranges
   then comparing just those ranges' 18,581 keys found: user:4242, user:77, user:90001
   ```
   The tree walk is cheaper (19 comparisons instead of 47), but each bad range now holds about 6,000 keys, so the replicas must compare 18,581 keys instead of 305. The tree only narrows a difference down to a leaf; everything inside that leaf still has to be sent.
   </details>

2. **`BUCKETS = 65_536`**: far more, far smaller ranges.
   <details><summary>Answer</summary>

   <!-- predict: BUCKETS = 1024 => BUCKETS = 65_536 -->
   ```text
   walking down only where hashes differ: 91 hash comparisons found 3 bad ranges
   then comparing just those ranges' 5 keys found: user:4242, user:77, user:90001
   proof: 16 hashes (512 bytes) for 65,536 leaves
   ```
   Now it's the other way round: 5 keys to compare, but 91 hash comparisons, a 16-hash proof, and a tree of 65,536 leaves that every replica must keep up to date. Both costs grow with log2 of the leaf count or with keys per leaf, so the leaf count is a dial between them, not a setting with one right answer.
   </details>

## Trade-offs

| Leaf size | Small leaves (many) | Large leaves (few) |
|---|---|---|
| Tree size and build cost | Bigger | Smaller |
| Data re-sent per mismatched leaf | Little | A lot: the whole leaf range |
| Precision of the diff | High | Low |

- **Both sides must use the same leaves.** The diff only works if both trees cover identical key ranges. When ownership changes (a node joins the ring, chapter 03), trees must be rebuilt for the new ranges.
- **Building the tree reads everything.** Hashing all the data is expensive I/O, so repairs are scheduled, throttled, and done range by range. Updating a single leaf afterwards is cheap: just the log₂(n) hashes on its path.
- **The diff tells you *where*, not *which side is right*.** Once you know range 4242 differs, you still need a rule to resolve it, such as the newest timestamp or version vectors.
- **What this chapter leaves out:** consistency proofs (showing a newer append-only log extends an older one without rewriting history) and incremental tree maintenance.

## How it's done in production

- **Amazon Dynamo** (2007 paper) lists "anti-entropy using Merkle trees" as its technique for recovering from permanent failures, with the stated advantage that it "synchronizes divergent replicas in the background".
- **Apache Cassandra** repair "compares the data with merkle trees, which are a hierarchy of hashes", and synchronizes data between nodes for the token ranges they share, the key-range leaves of part 1.
- **RFC 6962** (Certificate Transparency) defines this chapter's tree: the leaf hash is SHA-256(0x00 ‖ data), an inner node is SHA-256(0x01 ‖ left ‖ right), and it states that "this domain separation is required to give second preimage resistance". RFC 6962 has since been obsoleted by RFC 9162 (Certificate Transparency version 2.0).

## Interview angle

1. "How do replicas find out which keys differ without sending all the data?" Merkle trees over the same key ranges: compare roots, descend only where hashes differ, then exchange just the mismatched ranges. *Likely follow-up:* what's the cost for d differences among n leaves? Roughly d × log n comparisons.
2. "What's an inclusion proof, and how big is it?" The sibling hashes along the path to the root, log₂(n) of them. The verifier recomputes the root from the leaf and the proof, and trusts only the root. *Likely follow-up:* why does the verifier need the leaf's index? To know, at each level, whether the sibling goes on the left or the right. It must also reject an index outside the tree, as this chapter's `verify` does.
3. "Why hash leaves and inner nodes differently?" Otherwise an inner node's bytes can be presented as a leaf, giving two datasets the same root (a second-preimage attack). Prefixes like 0x00 and 0x01 separate the two. *Likely follow-up:* which real system does this? Certificate Transparency: RFC 6962 hashes leaf data with a 0x00 prefix and inner nodes with 0x01 for exactly this reason.
4. "How do you choose leaf granularity for repair?" It's a trade-off between tree size and how much data you re-send per mismatch. Fine leaves suit data with many small, scattered divergences. *Likely follow-up:* what do leaves that are too coarse cost you? One changed key forces the whole leaf's range to be compared or re-sent, so a few scattered changes can re-send most of the data.
5. "A node joined and token ranges moved. Can you still compare trees?" Only for ranges both sides cover identically. Rebuild trees for the new ownership before repairing. *Likely follow-up:* why can't you compare trees over different ranges? Their roots summarize different sets of keys, so they differ even when every shared key matches.
6. "Your repair keeps finding the same ranges different. Why?" Writes are still landing during the repair (concurrent updates), clocks or timestamps disagree, or a bug makes replicas serialise data differently, so the hashes never match even when the logical data does. Hash a canonical encoding. *Likely follow-up:* what's a canonical encoding? One exact byte layout for each logical value (field order, number format, no optional whitespace), so equal data always produces the same hash.
7. "Where else do Merkle trees show up?" Certificate Transparency logs, content-addressed storage, file-sync tools that compare directory trees, and blockchains, anywhere you need to verify a large dataset against one trusted hash. *Likely follow-up:* what do those uses have in common? Someone holds a root hash they trust and needs to check part of a large dataset without downloading all of it.
8. "Why not just hash the entire dataset once?" One hash tells you *whether* anything differs, not *what*. The tree's structure is what lets you narrow the search and produce small proofs. *Likely follow-up:* how many comparisons does the tree need to find a difference? Two children per level on the way down, so about 2 x log2 of the number of leaves for one difference. The demo found 3 differences among 100,000 keys with 47 hash comparisons.

## Red flags

What makes an interviewer mark you down on this topic:

- Comparing replicas by sending all the data.
- Hashing leaves and inner nodes the same way.
- Building trees over different key ranges on each replica.
- Expecting the diff to say which replica is right.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Cheap updates:** change one leaf and recompute only its path. *Hint:* only cached ranges `(start, end)` with `start <= index < end` contain the leaf.
2. **Build from a dictionary:** bucket a key-value store into leaves, like the demo. *Hint:* a `classmethod`; bucket with the first 4 bytes of `sha256(key)`.

## Go further

- [RFC 6962 §2.1](https://www.rfc-editor.org/rfc/rfc6962#section-2.1): Merkle Tree Hash, leaf and node prefixes (obsoleted by [RFC 9162](https://www.rfc-editor.org/rfc/rfc9162)).
- Apache Cassandra, [Repair](https://cassandra.apache.org/doc/latest/cassandra/managing/operating/repair.html): Merkle-tree comparison between replicas.
- DeCandia et al., [Dynamo](https://www.allthingsdistributed.com/files/amazon-dynamo-sosp2007.pdf) (SOSP 2007), Table 1: anti-entropy with Merkle trees.
