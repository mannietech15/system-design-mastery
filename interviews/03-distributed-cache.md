# Mock Interview 3 · Design a Distributed Cache

> "Design a distributed in-memory cache, like a Memcached or Redis cluster, for our services."

## 1. Clarify (5 min)

- **What's cached?** *Database query results and rendered objects, about 1 KB each.*
- **How much?** *Assume 100 million hot keys.*
- **Consistency?** *Slightly stale reads are fine; the database is the source of truth.*
- **Availability?** *Losing a node must not take the site down.*

## 2. Estimate (5 min)

- **Data:** 100 million × 1 KB = **100 GB**.
- **Nodes:** with about 32 GB usable per node, that's 4 nodes for one copy, and **8 with 2 copies** of each key.
- **Traffic:** assume 500,000 reads per second. Spread over 8 nodes, about 62,500 per node: fine for an in-memory store, as long as no single key is too hot.

## 3. API and data (5 min)

- `get(key) -> value | miss`, `set(key, value, ttl)`, `delete(key)`
- Each node: a hash map plus an eviction order (LRU), with a TTL per entry.

## 4. High-level design (10 min)

```
app servers (client library knows the ring) --> cache node A, B, C, ... (each an LRU)
                    | miss
                    v
                database
```

Clients hash each key onto a ring of nodes and talk to the owner directly. There's no proxy hop. The ring membership comes from gossip or a config service.

## 5. Deep dives (15 min)

**Eviction.** ([chapter 02](../02-lru-cache/))
Each node is an LRU cache: a hash map plus a doubly linked list gives O(1) get and put. Mention the scan problem, where one big batch read flushes the useful entries, and that production caches protect against it (memcached splits its LRU into segments).

**Which node owns a key?** ([chapter 03](../03-consistent-hashing/))
Never `hash(key) % N`. In the chapter 03 demo, adding a 5th server moved 80% of keys with `% N` and 17% with a hash ring. For a cache, a moved key is a miss that lands on the database, so `% N` turns every scale-up into a database stampede. Use virtual nodes: with 1 point per server, the busiest server got 3.18x its fair share; with 100, 1.17x.

**Membership and failure detection.** ([chapter 15](../15-gossip-protocol/))
Nodes gossip heartbeats, and clients learn the ring from them. Tune the timeout: in the chapter 15 demo, a short timeout let every node learn of a crash in 9 rounds instead of 14, but 2,447 healthy pairs were wrongly suspected instead of 270.

**Replicas drifting apart.** ([chapter 17](../17-merkle-trees/))
With 2 copies per key, replicas diverge after failures. Merkle trees find the differences cheaply: 47 hash comparisons found 3 bad keys among 100,000 in the chapter 17 demo.

**Hot keys.**
Consistent hashing balances key *counts*, not traffic. A celebrity's profile can melt its node. Replicate hot keys to several nodes, or cache them in the app servers' memory too.

**Cache stampede.** ([chapter 20](../20-caching-strategies/))
When a popular key expires, every request that arrives before it's refilled misses and hits the database. In the chapter 20 demo, a key read 200 times a second that took 0.2 s to recompute sent about 41 loads to the database. Single-flight (one request refills, the rest wait) cut that to 1 but still made about 41 requests wait. XFetch, where requests refresh the key early with a probability that rises near expiry, also cut it to 1, and only 1 request waited.

## 6. Follow-ups you'll get

1. **"How do you keep the cache consistent with the database?"** Cache-aside: delete on write, with a TTL as a safety net. Know the race where a slow reader puts an old value back just after the delete.
2. **"A node dies. What happens?"** Its keys miss until refilled; with virtual nodes the load spreads over all survivors. Warm the replacement gradually.
3. **"Why not use one huge server?"** Memory limits, a single point of failure, and no headroom for growth.
4. **"Write-through or cache-aside?"** Write-through keeps reads warm but slows writes; cache-aside is simpler and the common default. On the chapter 20 workload, cache-aside hit 65.8% and write-through 95.0%. Write-back cut database writes by 26%, but a cache crash lost 13 updates for good, so never use it for data you can't lose.

## 7. Red flags interviewers notice

- `hash % N` to choose a node.
- No answer for hot keys or stampedes.
- Treating the cache as the source of truth.
- No mention of what happens when a node fails.
