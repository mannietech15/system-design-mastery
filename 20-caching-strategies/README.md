# 20 · Caching Strategies

> Choose how a cache sits in front of your database, and survive the moment a popular entry expires.

![Write paths and a cache stampede](../assets/20-caching-strategies.svg)

## The problem

Chapter 02 built an LRU cache. Putting one in front of a real database raises questions that eviction doesn't answer:

- Who fills the cache: the application on a miss, or every write?
- On a write, do you update the cached copy, delete it, or skip the database for now?
- Your homepage's "trending" entry expires at 12:00:00. In the next 200 ms, 40 requests all see the miss and all run the same expensive query. The database, already busy, slows down, which makes the query take longer, which lets more requests pile in.

That last one is a **cache stampede** (also called dog-piling), and it turns a cache from a shield into a trigger.

## How it works

**Three write strategies:**

- **Cache-aside** (lazy loading): reads check the cache; on a miss the app loads from the database and stores a copy. On a write, update the database and **delete** the cached copy. Delete, don't update: if two writers update the cache in the wrong order, the older value can win and stay cached.
- **Write-through:** every write goes to the database *and* the cache, so the cache is always warm. The cost: every write does extra work, even for data nobody reads.
- **Write-back** (write-behind): writes go only to the cache, marked **dirty**, and reach the database later in batches. Ten writes to one key between flushes cost one database write. The cost: if the cache dies before a flush, those writes are **gone**.

**Three defences against stampedes:**

- **Naive:** every request that finds the entry expired recomputes it. The stampede size is roughly *request rate × recompute time*.
- **Single-flight** (request coalescing): the first miss recomputes; every other request for that key waits for that one result. One database load, but everyone waits.
- **Probabilistic early refresh (XFetch):** *before* expiry, each request recomputes early with a probability that rises as expiry approaches. Usually one request refreshes the entry a little early and nobody ever sees it expire.

## The code

All in [caching.py](caching.py):

- [`CacheAside`](caching.py#L42-L68): the delete-on-write is [line 68](caching.py#L68), with the comment explaining why.
- [`WriteThrough`](caching.py#L71-L74) overrides only `set`; [`WriteBack`](caching.py#L77-L96) adds a dirty set ([line 84](caching.py#L84)), `flush` and `crash`.
- [`simulate_hot_key`](caching.py#L106-L146): one hot entry expiring, under each defence. [Lines 133-134](caching.py#L133-L134) is XFetch's test from the paper: recompute if `now - delta * beta * ln(random()) >= expiry`. Since `ln(random())` is negative, each request "pretends it's slightly later than it is", by a random amount that's usually small and occasionally large.

## Run it

```bash
python demo.py
python demo.py --seed 7    # a different random run
python -m unittest
```

The demo is a simulation: a counting in-memory database, skewed request popularity, and Poisson arrivals from seeded generators. Real output:

![Animated recording of python demo.py](../assets/demos/20-caching-strategies.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: a counting in-memory database; 10,000 requests over 500 keys, 30% writes

[1/3] Same workload, three strategies
      strategy        cache hit rate  db reads  db writes
      cache-aside              65.8%     2,393      2,994
      write-through            95.0%       350      2,994
      write-back               95.0%       350      2,205

[2/3] Write-back flushes every 100 requests. It cut database writes by 26%,
      but when the cache node crashed 50 requests before the end, 13 updates were lost for good.

[3/3] A hot key (200 requests/s) expires; recomputing it takes 0.2 s. Average of 200 runs:
      defence         db loads  requests that waited  refreshed early by
      naive               40.6                  40.6              0.00 s
      single-flight        1.0                  40.6              0.00 s
      xfetch               1.0                   1.0              0.84 s

RESULT: write-back saved 26% of database writes and lost 13 on a crash.
        When the hot key expired, naive caching sent 41 reloads to the database;
        single-flight sent 1 but made 41 requests wait; XFetch refreshed
        0.84 s early and only 1 request waited.
```
<!-- demo-output:end -->

What to notice:

- **Cache-aside's hit rate (65.8%) is far below write-through's (95.0%)** on the same workload, because every write deletes the cached copy and the next read misses. That's 2,393 database reads against 350.
- **Write-back cut database writes by 26%** by coalescing repeated writes, and lost 13 updates when the cache node crashed. Both numbers come from the same design choice.
- **The naive stampede averaged about 41 reloads,** matching *rate × recompute time* (200 × 0.2 = 40). Single-flight cut that to 1 load but kept 41 requests waiting. XFetch refreshed about 0.84 s early, so the entry never expired and only the one request doing the refresh waited.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`FLUSH_EVERY = 1000`**: write-back flushes every 1,000 requests instead of every 100. What do you gain, and what do you risk?
   <details><summary>Answer</summary>

   <!-- predict: KEYS, OPS, WRITE_SHARE, FLUSH_EVERY = 500, 10_000, 0.3, 100 => KEYS, OPS, WRITE_SHARE, FLUSH_EVERY = 500, 10_000, 0.3, 1000 -->
   ```text
   write-back               95.0%       350      1,235
   but when the cache node crashed 50 requests before the end, 123 updates were lost for good.
   ```
   Database writes fall from 2,205 to 1,235 (59% saved instead of 26%), because more repeat writes to a hot key collapse into one flush. But the crash now loses 123 updates instead of 13: everything since the last flush. The flush interval is literally how much data you agree to lose.
   </details>

2. **`RECOMPUTE = 1.0`**: the hot key now takes a full second to rebuild instead of 0.2 s.
   <details><summary>Answer</summary>

   <!-- predict: RATE, RECOMPUTE, TRIALS = 200, 0.2, 200 => RATE, RECOMPUTE, TRIALS = 200, 1.0, 200 -->
   ```text
   naive              200.0                 200.0              0.00 s
   xfetch               1.0                   1.0              5.81 s
   ```
   Naive caching now sends 200 reloads, one per request that arrives during the rebuild: a stampede grows with rate times recompute time. XFetch still loads once, but it starts refreshing 5.81 s early instead of 0.84 s, because it scales how early it refreshes by how expensive the recompute is. A slow value is refreshed long before it expires.
   </details>

## Trade-offs

| | Cache-aside | Write-through | Write-back |
|---|---|---|---|
| Hit rate after writes | Lower: writes invalidate | High | High |
| Write cost | Database only | Database + cache | Cache only, database later |
| Risk | Stale reads in rare races | Caching data nobody reads | Losing unflushed writes |
| Typical use | The default | Read-heavy data read soon after writing | Counters, metrics, anything loss-tolerant |

| Stampede defence | Database loads | Who waits | Cost |
|---|---|---|---|
| Naive | About rate × recompute time | Everyone who missed | Overload exactly when the database is busiest |
| Single-flight | 1 | Everyone who missed, for up to one recompute | Latency spike, needs coordination across servers |
| XFetch | About 1 | Only the refreshing request | Refreshes slightly early; needs the recompute time stored |
| Stale-while-revalidate (Challenge 2) | 1 | Nobody | Briefly serves stale data |

- **Single-flight within one process is easy; across 50 app servers it needs a shared lock** (chapter 09), or each server still sends its own load.
- **Cache-aside still has one race:** a slow reader loads the old value, a writer updates the database and deletes the cache, then the reader stores the old value. It stays stale until its TTL expires. Short TTLs bound the damage.
- **Negative caching** (remembering that a key doesn't exist) stops repeated lookups of missing keys from always reaching the database. That's Challenge 1.
- **What this chapter leaves out:** TTLs and eviction (chapter 02), distributed invalidation across many cache nodes, and CDN caching (chapter 21).

## How it's done in production

- **Amazon ElastiCache** documents both main strategies. Lazy loading (cache-aside) lists "stale data" among its disadvantages, and write-through "adds data or updates data in the cache whenever data is written to the database."
- **Go's `singleflight` package** (in `golang.org/x/sync`) is the standard building block for request coalescing: "Package singleflight provides a duplicate function call suppression mechanism."
- **XFetch** comes from Vattani, Chierichetti and Lowenstein, "Optimal Probabilistic Cache Stampede Prevention" (VLDB 2015). The paper describes the stampede arithmetic used here: "if the cache item is accessed 10 times per second, and the recomputation of the item takes 3 seconds, then 30 requests will recompute the item." Its Figure 3 gives the algorithm implemented on line 128, with β defaulting to 1, and its experiments use real request data from Goodreads.

## Interview angle

1. "Cache-aside or write-through?" Cache-aside by default: simple, and the cache only holds data that's read. Write-through when data is read right after it's written and stale reads hurt. *Likely follow-up:* why delete on write instead of updating? Two concurrent writers can update the cache out of order and leave the older value.
2. "What's a cache stampede, and how do you prevent it?" Many requests miss a hot entry at once and all hit the database. Use request coalescing (single-flight), early probabilistic refresh, or serve stale while one request refreshes. *Likely follow-up:* what does single-flight cost? The waiting requests are all as slow as the one load, and if that load fails, they all fail together.
3. "When is write-back acceptable?" When losing the last few seconds of writes is tolerable (view counters, metrics), or when the cache is itself replicated and durable. Never for payments. *Likely follow-up:* what happens to buffered writes when the cache crashes? They're gone. In the demo, a crash near the end lost 13 updates for good.
4. "Your cache hit rate dropped after a deploy. What happened?" New cache keys (a changed format, a version bump), a shorter TTL, a write path that now invalidates more, or traffic skew changed. Compare hit rate per key prefix. *Likely follow-up:* how would you catch it during the deploy? Watch hit rate and database load as deploy metrics, and roll out to a small share of servers first.
5. "Attackers request random non-existent IDs. What happens?" Every request misses the cache and hits the database (cache penetration). Cache misses too, with a short TTL, or put a Bloom filter (chapter 08) in front. *Likely follow-up:* what's the risk of caching misses? An ID created right after its miss was cached looks missing until the short TTL expires. Keep that TTL short, or delete the entry when the ID is created.
6. "How do you keep caches in 3 regions consistent?" Usually you don't, fully: invalidate by publishing change events (chapter 06) and keep TTLs short. Read-your-writes needs routing the user to their write region. *Likely follow-up:* what if an invalidation event is lost? That region serves stale data until the TTL expires. That's why TTLs stay as a safety net even with events.
7. "Single-flight on 50 servers: how?" Per-process coalescing still leaves 50 loads; add a distributed lock or lease per key (chapter 09), or route each key to one server with consistent hashing (chapter 03). *Likely follow-up:* which would you pick? Routing each key to one server is simpler and needs no lock service. A lease per key suits setups where any server can receive any request.
8. "How would you warm a cache before launch?" Replay recent production reads or precompute the hot keys, and ramp traffic gradually. A cold cache under full load is a stampede on every key at once. *Likely follow-up:* how do you know it's warm enough? Watch the hit rate on the warm-up traffic, and ramp up only once it's close to what you see in steady production.

## Red flags

What makes an interviewer mark you down on this topic:

- Updating the cache on write instead of deleting it, with no mention of ordering races.
- No answer for a hot key expiring under load.
- Write-back for data that must never be lost.
- Treating the cache as the source of truth.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Negative caching:** remember that a key doesn't exist so repeat misses skip the database. *Hint:* store a sentinel object (not `None`) for "known missing", and make sure `set` replaces it.
2. **Stale-while-revalidate:** a fourth stampede defence where nobody waits. *Hint:* after expiry, start one recompute and keep serving; don't count anyone as waiting.

## Go further

- Vattani, Chierichetti and Lowenstein, [Optimal Probabilistic Cache Stampede Prevention](https://www.vldb.org/pvldb/vol8/p886-vattani.pdf) (VLDB 2015).
- AWS, [Caching strategies](https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/Strategies.html) (ElastiCache): lazy loading and write-through.
- Go, [`golang.org/x/sync/singleflight`](https://pkg.go.dev/golang.org/x/sync/singleflight).
- Chapter [02 · LRU Cache](../02-lru-cache/) and chapter [21 · CDN & Edge Caching](../21-cdn-edge-caching/).
