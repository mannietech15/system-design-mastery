# System Design Cheat Sheet

Every chapter on one page: the idea, the trade-off, a number worth remembering (from that chapter's real demo run), and the interview question it answers. Read it the night before an interview, then open the chapter for anything you can't explain out loud.

## Handling traffic

| Chapter | The idea in one line | The trade-off | Remember | Answers |
|---|---|---|---|---|
| [01 Rate Limiter](01-rate-limiter/) | Token bucket: spend a token per request, refill at a steady rate | Token bucket forgives bursts; a sliding window remembers them | Right after a 30-request burst, the bucket allowed 9 more, the window 0 | "Design a rate limiter" |
| [04 Load Balancer](04-load-balancer/) | Send each request to a healthy backend, chosen by a strategy | Round robin is stateless; least connections adapts to slow servers | Least connections cut average time from 4.67 to 2.53 ticks | "How does a load balancer detect a dead server?" |
| [07 Circuit Breaker](07-circuit-breaker/) | After too many failures, fail fast, then probe with a few trial calls | Protects you and the dependency, but rejects some calls that would have worked | 73 timeouts became instant failures; it tripped 2.4 s late | "How do you stop cascading failures?" |
| [13 Idempotency & Retries](13-idempotency-and-retries/) | Same key means same result; retry with backoff and jitter | Keys cost storage and coordination; retries can amplify outages | Lost replies charged 181 customers twice without keys, none with | "How do you make a payment API safe to retry?" |
| [24 Distributed Tracing](24-distributed-tracing/) | Pass a trace ID in `traceparent`; every service records a span; follow the critical path | Head sampling is cheap but misses errors; tail sampling keeps them but buffers every span | Halving pricing saved 0 ms, recommendations 29 ms; head kept 4 of 34 failures | "A request is slow and every dashboard looks fine. Why?" |

## Storing and finding data

| Chapter | The idea in one line | The trade-off | Remember | Answers |
|---|---|---|---|---|
| [02 LRU Cache](02-lru-cache/) | Hash map + doubly linked list = O(1) get and put, evict the least recent | LRU is simple, but one big scan flushes it | 1% of keys cached served 21% of requests | "Implement an LRU cache" |
| [03 Consistent Hashing](03-consistent-hashing/) | Keys and servers on a ring; a key belongs to the next server clockwise | More virtual nodes mean better balance but more state | Adding a server moved 80% of keys with `% N`, 17% with a ring | "How do you shard a cache?" |
| [05 URL Shortener](05-url-shortener/) | Base62 codes, a store, and a cache in front of the read path | Sequential codes are short but enumerable; random ones need collision checks | 62⁷ is 3.5 trillion codes | "Design TinyURL" |
| [20 Caching Strategies](20-caching-strategies/) | Cache-aside, write-through or write-back; protect hot keys from stampedes | Write-through keeps hits high but writes more; write-back saves writes but can lose them | A naive stampede is about rate x recompute time (about 41 loads in the demo) | "How do you stop a cache stampede?" |
| [21 CDN & Edge Caching](21-cdn-edge-caching/) | Serve from an edge near the user; revalidate with ETags; normalize the cache key | Longer lifetimes cut origin load but need purging | 50,000 requests became 10,565 at the origin; a raw cache key dropped hits from 79% to 34% | "How does a CDN make a site faster?" |
| [22 Inverted Index & Search](22-search-inverted-index/) | For each word, the sorted IDs of documents containing it; intersect lists, rank with BM25 | Fast reads, but every write updates many lists | "lonuwa shoes" checked 405 postings instead of 50,000 titles | "Design search for an online shop." |
| [08 Bloom Filter](08-bloom-filter/) | k hashes set k bits; any 0 means "definitely not here" | Tiny memory, but false positives and no deletes | About 10 bits per key for 1% false positives | "How do you skip disk reads for missing keys?" |
| [27 Database Indexes](27-database-indexes/) | Keep a sorted copy of a column: a B-tree edits pages in place, an LSM tree writes sorted files and merges them later | A B-tree reads predictably but suffers from random inserts; an LSM tree writes cheaply but needs Bloom filters and merging | One row in 4 pages instead of 1,000; random IDs made the B-tree write 33x as many pages as increasing IDs | "Why is this query slow?", "UUID or auto-increment?" |
| [12 Database Sharding](12-database-sharding/) | Split rows across databases by range or by hash of a shard key | Range keeps scans cheap but creates hot shards; hash spreads load but scatters scans | Increasing IDs sent 100% of new writes to one range shard | "How would you shard this table?" |
| [16 Geohashing](16-geohashing/) | Interleave latitude and longitude bits into a string; nearby means shared prefix | Simple and indexable, but cells have edges | Points 69 m apart can share no prefix: always search 9 cells | "Design nearby drivers" |

## Never losing a write

| Chapter | The idea in one line | The trade-off | Remember | Answers |
|---|---|---|---|---|
| [06 Message Queue](06-message-queue/) | Receive hides a message; only an ack deletes it | At-least-once means duplicates, so consumers must be idempotent | Exactly-once delivery isn't a thing; exactly-once *effect* is | "How do you guarantee a message is processed?" |
| [11 Write-Ahead Log](11-write-ahead-log/) | Append the change and fsync before acknowledging; replay on restart | Every fsync costs latency; group commit trades a little delay for throughput | A torn last record is safe to cut; damage mid-log is not | "How does a database survive a crash?" |
| [28 Transactions & Isolation](28-transactions-and-isolation/) | Each isolation level decides which version a read sees and what is checked at commit; serializable checks what you read, not only what you wrote | Stronger levels stop more bugs but refuse more commits, so your code must retry | Two buyers, one seat: snapshot sold 11 of 10. Orders gone wrong out of 86: read committed 57, snapshot 36, serializable 0 | "How do you stop a double booking?" |
| [14 Event Sourcing](14-event-sourcing/) | Store events, not state; state is a fold over the events | Full history and time travel, but harder reads and schema changes | Without a version check, two withdrawals overdrew an account to -50 | "How would you build an auditable ledger?" |
| [19 Database Replication](19-database-replication/) | A primary streams its log to replicas; promote the freshest one on failure | Faster acknowledgements (async) risk losing confirmed writes; sync waits for the slowest replica | Async lost 3 confirmed writes; semi-sync 0, or 27 if its acking replica died too | "How do you scale reads and survive a primary failure?" |
| [23 Stream Processing & Windowing](23-stream-windowing/) | Window by event time; a watermark decides when a window is done; allowed lateness publishes corrections | Waiting longer is more complete but later; lateness costs memory | 30 s wait: 96.7% complete first results; 15 min lateness: exact | "Design a real-time dashboard of events per minute." |

## Coordinating many machines

| Chapter | The idea in one line | The trade-off | Remember | Answers |
|---|---|---|---|---|
| [09 Distributed Lock](09-distributed-lock/) | Leases expire; fencing tokens stop paused holders | Locks need the protected resource's cooperation to be safe | A paused client overwrote newer data despite a working lock service | "How do you make sure only one worker runs a job?" |
| [10 Leader Election](10-leader-election/) | Terms, one vote per term, majority wins, random timeouts | Short timeouts mean fast failover but more false elections | Identical timeouts deadlocked 100 of 100 elections | "How do nodes elect a leader?" |
| [15 Gossip Protocol](15-gossip-protocol/) | Random peers swap state each round; news spreads like an infection | Scales to thousands of nodes, but only eventually consistent | 10,000 nodes learned an update in 11 rounds | "How do 5,000 nodes track membership?" |
| [17 Merkle Trees](17-merkle-trees/) | Hash of hashes; equal roots mean equal data, and you descend only where they differ | Leaves too big send extra data; too small make the tree large | 47 comparisons found 3 bad keys among 100,000 | "How do replicas find what differs?" |
| [18 Raft Consensus](18-raft-consensus/) | A replicated log; commit on a majority; only up-to-date nodes can win votes | Every write costs a majority round trip | 0 safety violations in 200 chaos runs with the vote rule, 143 without | "How do machines agree on a sequence of writes?" |

## Security

| Chapter | The idea in one line | The trade-off | Remember | Answers |
|---|---|---|---|---|
| [25 Authorization](25-authorization/) | Check "may this user do this to this object?" on every request, in one place, deny by default | A 404 hides which IDs exist but confuses users who should ask for access | Checking only the login, one user read 2,987 others' documents; checking every request, 0 | "How do you stop users reading each other's data?" |

## Planning

| Chapter | The idea in one line | The trade-off | Remember | Answers |
|---|---|---|---|---|
| [26 Capacity Estimation](26-capacity-estimation/) | Per second = per day / 100,000; plan for peak; in flight = rate x time (Little's Law); divide by 0.7 for headroom | A lower utilization target buys room for bursts with more servers | Rounding cost at most 22%; Little's Law 154.2 predicted, 154.3 measured; one worker at 95% busy: 16x its work time | "How many servers do you need?" |

## Rules of thumb that come up in every interview

- **A majority of n is n / 2 + 1** (rounded down for the division). 5 nodes survive 2 failures; 4 survive only 1.
- **Retries need idempotency.** If an operation isn't idempotent, retrying it is a bug waiting to happen.
- **Every cache needs an invalidation story** and a TTL as a safety net.
- **Shard by how you query,** not by how you insert.
- **Say what you'd do when a dependency fails,** for every dependency you draw.
- **Estimate first.** The read/write ratio and data size usually decide the design. The figures to do it with are in [NUMBERS.md](NUMBERS.md).
