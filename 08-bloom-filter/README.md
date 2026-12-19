# 08 · Bloom Filter

> Answer "is this key here?" with "definitely not" or "probably", using about 10 bits per key.

![A 16-bit Bloom filter with a true negative and a false positive](../assets/08-bloom-filter.svg)

## The problem

Your database keeps data in many files on disk. A read for `user:42` could mean opening every file to look for it, and most of those files don't contain it. Each pointless disk read costs milliseconds. Or your signup form wants to say "username taken" without querying the database for every keystroke. Or a crawler wants to skip the billion URLs it has already visited without keeping a billion URLs in memory.

All three need the same thing: a cheap way to rule keys *out*.

## How it works

A **Bloom filter** is an array of *m* bits, all starting at 0, plus *k* hash functions.

- **Add a key:** hash it *k* ways to get *k* positions, and set those bits to 1.
- **Check a key:** hash it the same way. If **any** of its bits is 0, the key was **definitely never added**, because adding it would have set that bit. If all *k* bits are 1, the key was **probably** added.

"Probably" because other keys may have set those same bits between them. That's a **false positive**: the filter says "maybe" for a key it never saw. It can never give a **false negative**, though. It never says "no" to a key you added. That one-sided error is what makes it useful: a "no" lets you skip the expensive work with complete safety.

**Sizing.** For *n* keys and a target false-positive rate *p*, the standard formulas are *m* = −*n* ln *p* / (ln 2)² bits and *k* = (*m*/*n*) ln 2 hashes. For 1%, that's about 9.6 bits and 7 hashes per key, regardless of how long the keys are.

## The code

All in [bloom_filter.py](bloom_filter.py):

- [`optimal_size`](bloom_filter.py#L23-L37): the two formulas above.
- [`_positions`](bloom_filter.py#L55-L67): computing 7 separate hashes would be slow, so it takes one 128-bit BLAKE2 hash, splits it into two halves *h1* and *h2*, and uses *h1 + i·h2* for *i* = 0..k−1. This **double hashing** behaves like *k* independent hashes for a Bloom filter at the cost of one. The step is nudged until it shares no factor with *m*, so an item's *k* positions are always *k* different bits (when *k* is at most *m*). An odd step alone isn't enough: with *m* = 9, a step of 3 visits only 3 bits.
- [`add`](bloom_filter.py#L69-L79) and [`__contains__`](bloom_filter.py#L81-L86): set bits, then check that *all* of them are set. The bits are packed 8 to a byte in a `bytearray`, which is where the memory saving comes from.
- [`predicted_false_positive_rate`](bloom_filter.py#L88-L91): (1 − e^(−kn/m))^k, compared against the measured rate in the demo.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: the keys are generated strings, and disk reads are counted, not performed. Real output:

![Animated recording of python demo.py](../assets/demos/08-bloom-filter.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: 20,000 generated keys; disk reads are counted, not performed

[1/3] How big is a filter for 20,000 keys?
      target error   bits/key  hashes       size
      10.0%               4.8       3    11.7 KB
      1.0%                9.6       7    23.4 KB
      0.1%               14.4      10    35.1 KB
      For comparison, just the raw bytes of the keys: 184 KB, before any set overhead

[2/3] Add 20,000 keys to a 1% filter, then ask about 20,000 keys never added
      false negatives (added keys reported missing): 0
      false positives: measured 0.97%, predicted 1.00%
      disk reads for the 20,000 missing keys: 193 instead of 20,000

[3/3] Keep adding past the capacity it was sized for
      keys added     measured error
      20,000                  1.00%
      40,000                 15.67%
      100,000                83.17%

RESULT: 23.4 KB answered 'definitely not here' for 99% of missing keys,
        with zero false negatives.
        Overfilled 5x, the same filter was wrong 83% of the time. Size it for your real count.
```
<!-- demo-output:end -->

What to take from it:

- **Size:** a 1% filter for 20,000 keys is 23.4 KB. Just the raw characters of those keys are 184 KB, nearly 8 times more, and a real hash set adds per-entry overhead on top of that. The filter doesn't store keys at all, only bits.
- **Accuracy:** the measured false-positive rate (0.97%) matches the formula (1.00%) closely, and there were zero false negatives. Of 20,000 lookups for missing keys, only 193 would have touched disk.
- **The failure mode:** the filter doesn't know it's full. Add 5x the keys it was sized for and it says "probably" to most keys it never saw, without any error or warning. It just quietly stops saving you work.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`TARGET = 0.001`**: ask for ten times fewer false positives. How much bigger is the filter, and how many disk reads do the missing keys cost now?
   <details><summary>Answer</summary>

   <!-- predict: TARGET = 0.01 => TARGET = 0.001 -->
   ```text
   false positives: measured 0.09%, predicted 0.10%
   disk reads for the 20,000 missing keys: 18 instead of 20,000
   RESULT: 35.1 KB answered 'definitely not here' for 100% of missing keys,
   ```
   The filter grows from 23.4 KB to 35.1 KB, just 1.5 times bigger, and the wasted disk reads fall from 193 to 18. That's the Bloom filter's best trait: every extra 4.8 bits per key divides the error rate by ten (the table in part 1 shows it). Accuracy is cheap, so pick a small target rate; running out of room (part 3) is what really costs you.
   </details>

## Trade-offs

| | Bloom filter | Hash set | Counting Bloom filter | Cuckoo filter |
|---|---|---|---|---|
| Memory per key (1% error) | ~10 bits | The whole key plus overhead | ~4x a Bloom filter | Similar to Bloom |
| False positives | Yes | No | Yes | Yes |
| Delete | No | Yes | Yes | Yes |
| Must know size up front | Yes | No | Yes | Yes |

- **No deletes.** Clearing a key's bits might clear bits another key also uses, creating false *negatives*, which breaks the one guarantee you have. A **counting Bloom filter** stores a small counter per position instead of a bit, so it can decrement, at several times the memory.
- **Union is free.** Two filters with the same size and hashes can be merged with a bitwise OR. That's useful for combining filters built on different machines.
- **Adversaries.** If attackers can choose keys and know your hash function, they can craft keys that collide and push your false-positive rate up. A keyed hash (BLAKE2 accepts a secret key) prevents that.
- **What this chapter leaves out:** filters that grow (chaining new filters as old ones fill), and using the fraction of set bits to *estimate* how many keys were added.

## How it's done in production

- **RocksDB** builds Bloom filters for its data files, configured by `bits_per_key`. Its wiki describes the usual setting as about 10 bits per key and notes that 9.9 bits per key (1% false positives) is "99% as effective as 100 bits per key". That's the diminishing return the sizing table shows: going from 1% to 0.1% costs 50% more memory to save 0.9% of reads.
- **Apache Cassandra** keeps a Bloom filter per SSTable (its on-disk data files), so a read can skip files that can't contain the requested partition. The target is set with `bloom_filter_fp_chance`, which defaults to 0.01, or 0.1 for tables using `LeveledCompactionStrategy`. Lowering it uses more memory for fewer wasted disk reads.

## Interview angle

1. "How does a Bloom filter work, and what errors can it make?" A bit array plus *k* hashes. Add sets *k* bits; a check requires all *k*. It can give false positives but never false negatives. *Likely follow-up:* why can't you delete? Clearing shared bits would create false negatives.
2. "Size a filter for 1 billion keys at 1% error." About 9.6 bits per key, so 9.6 billion bits, which is roughly 1.2 GB, with 7 hash functions. Compare that with storing the keys. *Likely follow-up:* what if you can only afford half the memory? About 4.8 bits per key gives roughly 10% false positives instead of 1%. Work it out from the formula and say what that error costs downstream.
3. "Where would you put one in a database's read path?" Before each on-disk file lookup. A "no" skips the file. With many files per read, the false-positive rate per file adds up, which is why systems tune it per table. *Likely follow-up:* does a Bloom filter help a range scan? No. It answers "is this exact key here?", so a scan over a range of keys still reads every file that could overlap it.
4. "Your filter's false-positive rate is much higher than designed. Why?" It was sized for fewer keys than it now holds, the hash functions are poor or correlated, or someone is feeding it crafted keys. *Likely follow-up:* how do you fix a filter that's overfull? You can't lower its error in place. Rebuild a bigger one from the keys, or start a new filter for new keys and check both.
5. "How would you check usernames as the user types without hitting the database?" Keep a Bloom filter of taken usernames in memory or in the browser. "Definitely available" is answered instantly; "maybe taken" goes to the database to confirm. New signups must be added to the filter, and deleted accounts can't be removed, which only causes extra database checks, never wrong answers. *Likely follow-up:* what's the risk of shipping it to the browser? Anyone can download it and test names against it. That's fine for usernames, which are public anyway, but never for private data.
6. "How do you merge filters built on 100 machines?" OR them together, provided all of them use the same size and hash functions. The merged filter's false-positive rate is that of the combined key count, so size each one for the total. *Likely follow-up:* can you intersect them too? ANDing two filters gives one that answers "maybe in both", but its false-positive rate is higher than a filter built from the intersection directly.
7. "Bloom filter or a cache of recent misses?" A negative cache stores exact keys known to be missing, so it has no false positives but costs memory per key and goes stale when the key is created. A Bloom filter covers *all* absent keys in fixed memory but can't express "this key was created a moment ago" without being rebuilt. *Likely follow-up:* a scraper guesses random IDs. Which helps? The Bloom filter. Random guesses almost never repeat, so a cache of recent misses would almost never hit.
8. "How would you estimate how many distinct items have been added?" From the fraction of bits set: roughly *n* = −(*m*/*k*) ln(1 − fraction set). It's an estimate, but it costs nothing extra. For counting distinct items specifically, HyperLogLog is the better tool. *Likely follow-up:* when does that estimate break down? As the filter fills up. Once nearly every bit is set, very different counts give almost the same fraction, so the estimate gets very imprecise.

## Red flags

What makes an interviewer mark you down on this topic:

- Saying a Bloom filter can give false negatives. It can't.
- Deleting from a standard Bloom filter by clearing bits.
- Sizing it without knowing the expected item count.
- Using it where a false positive is unacceptable, rather than as a pre-check.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Union:** merge two filters with a bitwise OR. *Hint:* `bytearray(a | b for a, b in zip(...))`, and check the sizes match first.
2. **Estimate the count:** work out how many items were added from the bits alone. *Hint:* count set bits with `bin(byte).count("1")`, then apply the formula in the docstring.

## Go further

- RocksDB wiki, [RocksDB Bloom Filter](https://github.com/facebook/rocksdb/wiki/RocksDB-Bloom-Filter): `bits_per_key` and the 1% / 10 bits rule.
- Apache Cassandra, [Bloom Filters](https://cassandra.apache.org/doc/latest/cassandra/managing/operating/bloom_filters.html): per-SSTable filters and `bloom_filter_fp_chance` defaults.
- Python docs, [`hashlib.blake2b`](https://docs.python.org/3/library/hashlib.html#hashlib.blake2b): the hash used here, including its optional secret key.
