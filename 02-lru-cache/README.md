# 02 · LRU Cache

> Keep the data people actually use in memory, and throw out the rest, in O(1) time.

![Hash map plus doubly linked list](../assets/02-lru-cache.svg)

## The problem

Your product page loads in 400 ms because every view runs the same database query. Most of those views are for the same few hundred products, so you'd like to keep recent results in memory and skip the database for them. Memory is limited, though. You can hold 10,000 products, not 10 million.

That's a **cache**: a small, fast copy of data that is slow to fetch. When it's full and something new arrives, it has to **evict** (throw away) an entry. The question is which one. **LRU** (least recently used) evicts the entry nobody has touched for the longest time, betting that what was used recently will be used again soon.

## How it works

Two lookups have to be fast:

1. "Is key X in the cache?" A **hash map** (Python's `dict`) answers that in **O(1)**, which means the time doesn't grow with the number of entries.
2. "Which entry is the oldest?" A dict can't answer that. So entries also sit in a **doubly linked list**: each node points to the one before it and the one after it. The most recently used node is at the front, the least recently used at the back.

The dict maps each key straight to its node. That combination makes every operation O(1):

- **get(key)**: find the node through the dict, unlink it from where it is, and put it at the front.
- **put(key, value)** on a full cache: the node at the back is the oldest, so unlink it and delete its key from the dict. Then add the new node at the front.

Why doubly linked? To unlink a node you must fix its neighbour on *both* sides, and with a `prev` pointer you can reach the one before it without walking the list. The list also has a **sentinel** at each end (`HEAD`, `TAIL` in the diagram). These are dummy nodes with no data, so a real node always has neighbours and the code never needs an "am I at the edge?" check.

## The code

All in [lru_cache.py](lru_cache.py):

- [`_unlink`](lru_cache.py#L63-L65) and [`_push_front`](lru_cache.py#L67-L71): two and four pointer swaps. These are the only list operations, and neither loops.
- [`get`](lru_cache.py#L75-L85): a hit moves the node to the front. Reading counts as using.
- [`put`](lru_cache.py#L87-L105): updates in place if the key exists. Otherwise, when full, evicts the node just before the tail ([lines 96-101](lru_cache.py#L96-L101)) and returns it, so the caller can see what was dropped.
- `__contains__` is a plain check that does *not* count as a use. A test pins this down, because getting it wrong silently changes what gets evicted.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: the "database" is a function that builds a string, and the demo counts how often it would have been called. It uses **cache-aside**, the most common pattern: check the cache, and on a miss, load from the database and store the result. Real output:

![Animated recording of python demo.py](../assets/demos/02-lru-cache.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: an LRU cache in front of a pretend database

[1/2] Cache of size 5, reading: A B C D E A F B G C A H
      read  result  cache, most recent first    evicted
      A     miss    A
      B     miss    B A
      C     miss    C B A
      D     miss    D C B A
      E     miss    E D C B A
      A     hit     A E D C B
      F     miss    F A E D C                   B
      B     miss    B F A E D                   C
      G     miss    G B F A E                   D
      C     miss    C G B F A                   E
      A     hit     A C G B F
      H     miss    H A C G B                   F
      hits 2, misses 10, hit rate 17%

[2/2] 10,000 requests over 1,000 keys, popular keys asked for far more often
      cache size   % of keys  hit rate  database reads
      10                1.0%     20.8%           7,919
      50                5.0%     46.2%           5,385
      100              10.0%     57.4%           4,264
      200              20.0%     69.1%           3,090

RESULT: caching just 1.0% of the keys answered 21% of requests from memory;
        20.0% of the keys answered 69%. Skewed traffic is why small caches work.
```
<!-- demo-output:end -->

In part 1, look at the read of `F`. The cache is full, and `A` was the first key in, yet `B` is evicted. Reading `A` one step earlier moved it to the front. That one difference separates LRU from FIFO (first in, first out).

Part 2 is why caches are everywhere. Real traffic is **skewed**: a few keys are requested far more often than the rest. The demo models this with a **Zipf distribution**, where key number *n* is requested with weight 1/*n*. Under that skew, a cache holding 1% of the keys answers about a fifth of all requests, and 20% of the keys answers about two thirds.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`TRACE = "A B C D E F A B C D E F".split()`**: six keys read in a loop, through a cache of 5. How many hits?
   <details><summary>Answer</summary>

   <!-- predict: TRACE = "A B C D E A F B G C A H".split() => TRACE = "A B C D E F A B C D E F".split() -->
   ```text
   hits 0, misses 12, hit rate 0%
   ```
   Zero. Each key is evicted just before it's needed again, because LRU always throws out the oldest key and in a loop the oldest key is always the next one. This is LRU's worst case, and real workloads hit it: one full table scan or a nightly batch job reading every key once can flush a cache of everything popular. It's why databases protect their buffer pools against scans, and why some caches use smarter policies.
   </details>

2. **`KEYS = 10_000`**: ten times more keys, same cache sizes. Does the 200-entry cache's hit rate fall ten times, from 69%?
   <details><summary>Answer</summary>

   <!-- predict: KEYS = 1000 => KEYS = 10_000 -->
   ```text
   200               2.0%     46.7%           5,331
   ```
   No: it only falls to 47%. With popularity this skewed, the top 200 keys still get almost half of all requests, however many unpopular keys exist behind them. Hit rate depends on how traffic is spread, not on the size of the key space. That's why a cache holding 2% of your data can still absorb half the load.
   </details>

## Trade-offs

| | LRU | LFU (least frequently used) | FIFO | TTL only |
|---|---|---|---|---|
| Evicts | Longest since last use | Fewest uses | Oldest insert | Whatever has expired |
| Extra memory per entry | 2 pointers | A counter | 1 pointer | An expiry time |
| Good at | Recent items get reused | Stable favourites | Simplicity | Data that goes stale on a schedule |
| Weak at | One big scan flushes everything | Old favourites linger after they stop being popular | Ignores reuse completely | Doesn't bound memory by itself |

- **The scan problem.** A job that reads every row once, like a report or a crawler, pushes each row to the front, so the useful entries fall off the back. Production caches add protection against this (see memcached below).
- **TTL** (time to live) is about freshness, not space. Most real caches combine both: an entry leaves when it expires *or* when it's the eviction victim.
- **What this chapter leaves out:** the cache isn't thread-safe. Two threads calling `put` at once could corrupt the list pointers. A real in-process cache wraps the operations in a lock; CPython's own `lru_cache` does exactly that.

## How it's done in production

- **Redis** can act as a cache with a memory limit and an eviction policy, chosen with `maxmemory-policy`. Policies include `allkeys-lru`, `volatile-lru` (only keys with an expiry), `allkeys-lfu`, `volatile-ttl` and `noeviction`. Redis's LRU is an approximation: instead of keeping a full recency list, it samples a few keys at random and evicts the one idle longest. The docs show `maxmemory-samples 5` and say raising it to 10 is more accurate but costs more CPU.
- **memcached** used a plain doubly linked LRU up to version 1.4. Since 1.5.0 it splits the LRU into segments: HOT, a probation area for new items; WARM, which its author describes as "a buffer for scanning workloads"; and COLD, the least active items, which are evicted first.
- **Python's `functools.lru_cache`** (pure-Python version in CPython) uses a dict plus a circular doubly linked list, the same design as this chapter. It holds a lock around updates; the source comment says "linkedlist updates aren't threadsafe".
- **HTTP caches** (browsers, CDNs) use time-based freshness. A `Cache-Control: max-age=N` response header says the response becomes stale once it's older than N seconds (RFC 9111).

## Interview angle

1. "Implement an LRU cache with O(1) get and put." Use a hash map from key to node, plus a doubly linked list in recency order, with sentinels at both ends. *Likely follow-up:* why not a singly linked list? Unlinking a node needs its previous node, and finding that without `prev` means walking the list, which is O(n).
2. "Cache-aside vs. write-through?" With cache-aside, the app reads the cache, loads from the database on a miss, and stores the result; on writes it updates the database and deletes the cache entry. With write-through, every write goes to the cache and the database together, so reads are always warm but writes are slower. *Likely follow-up:* what goes wrong if you update the cache instead of deleting it? Two concurrent writers can leave the cache holding the older value.
3. "When would LRU perform badly?" A large one-time scan, or a loop over slightly more keys than the cache holds, which makes every request a miss. Fixes include LFU, segmented LRU, or not caching scan traffic at all. *Likely follow-up:* how does segmented LRU help with scans? New keys enter a probation segment and only move to the protected segment on a second hit, so a one-time scan churns probation and can't flush the keys that are reused.
4. "How do you size a cache?" Measure the hit rate against size, as in part 2 of the demo. Gains flatten out, so pick the point where more memory stops buying much. *Likely follow-up:* what if the hit rate keeps rising with size? Then the working set is bigger than the cache. Compare the cost of the extra memory with the database load it saves, and measure again when traffic changes.
5. "Your database recovers from an outage and the cache is empty. What happens?" Every request misses at once and hits the database, which can knock it over again. This is called a **cache stampede**. Mitigations include warming the cache before sending traffic, and letting only one request load each missing key while the rest wait. *Likely follow-up:* how do you warm a cache? Replay recently popular keys (for example from access logs) into it before it takes traffic, or shift traffic over gradually so it fills while the load is low.
6. "How would you make this cache thread-safe, and what does it cost?" The simplest fix is one lock around `get` and `put`. But in LRU even `get` changes the list (it moves the node to the front), so every read needs the exclusive lock and threads queue up on it. Common fixes: split the cache into N independent segments chosen by key hash, each with its own lock, or use an approximation where reads don't reorder anything. *Likely follow-up:* what do segments do to eviction? Each segment evicts its own least recently used entry, so the cache as a whole is only approximately LRU. That's usually a fair price for less lock contention.
7. "What is the CLOCK algorithm?" An approximation of LRU used widely in operating systems and databases. Entries sit in a circular buffer with a "referenced" bit that is set on every access. To evict, a pointer sweeps around the circle: if an entry's bit is set, it clears the bit and moves on; the first entry with the bit already clear is evicted. Reads only set a bit, with no list to reorder, so they are cheap and easy to make concurrent. *Likely follow-up:* what does CLOCK do when every bit is set? The pointer clears bits all the way around and evicts the entry it started at, so one eviction can sweep the whole buffer in the worst case.
8. "A user updates their profile. How do you stop the cache serving the old one?" Delete the cache entry when the database changes, and keep a TTL as a safety net. *Likely follow-up:* is that enough? No. A reader can load the old row just before the writer commits, then put it into the cache just *after* the writer's delete, so the stale value lives until the TTL. Mitigations include short TTLs, a second delete shortly after the write, or version numbers so an older value can never replace a newer one.

## Red flags

What makes an interviewer mark you down on this topic:

- Using a list scan to find the oldest entry: that's O(n), not O(1).
- Saying "cache everything" without discussing invalidation or TTLs.
- Forgetting that reads change recency, so even `get` needs a write lock.
- No mention of the stampede when a hot key expires.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Time to live:** entries older than `ttl` behave as missing. *Hint:* remember when each key was last `put`; on `get` and `in`, treat an old entry as absent and unlink it.
2. **Resize:** shrink or grow a live cache, evicting the oldest entries first. *Hint:* the node before `_tail` is always the next to go: loop until `len(self) <= new_capacity`.

## Go further

- Redis, [Key eviction](https://redis.io/docs/latest/develop/reference/eviction/): eviction policies and the sampled LRU approximation.
- memcached, [Replacing the cache replacement algorithm in memcached](https://memcached.org/blog/modern-lru/) (2018): segmented HOT / WARM / COLD LRU.
- CPython, [Lib/functools.py](https://github.com/python/cpython/blob/main/Lib/functools.py): `lru_cache` with a dict and a circular doubly linked list.
- [RFC 9111 §5.2.2.1](https://www.rfc-editor.org/rfc/rfc9111#section-5.2.2.1): the `max-age` response directive.
