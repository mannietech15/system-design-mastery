# 12 · Database Sharding

> Split one table across several databases, and choose the shard key knowing exactly which queries you're making expensive.

![Write share and query cost for three shard keys](../assets/12-database-sharding.svg)

## The problem

Your `orders` table has grown past what one database server can handle: too much data for its disks, too many writes for its CPU. You add more servers and split the rows between them. Each server's slice is a **shard**, and the column that decides where a row goes is the **shard key**.

Choosing the shard key is one of the hardest decisions to undo in a whole system. Every query that includes the shard key goes to one shard. Every query that doesn't must ask *all* of them. And if one shard gets most of the traffic, you've bought several servers but you're still limited by one.

## How it works

There are two basic ways to map a shard key to a shard.

**Range partitioning.** Each shard owns a contiguous range of keys: shard 0 has `order:0000` to `order:2499`, shard 1 the next range, and so on. Neighbouring keys live together, so "orders 4000 to 4099" is answered by one shard.

The catch is **keys that keep increasing**: order IDs, timestamps, auto-increment counters. Every *new* row has a bigger key than every existing row, so every insert lands on the **last** shard. That shard is **hot**; the others sit idle.

**Hash partitioning.** Compute `hash(key) % N` (or use consistent hashing, chapter 03). Increasing keys scatter evenly across shards, so writes are balanced. But neighbours are scattered too, so a range query must ask every shard and merge the answers. That's called **scatter-gather**.

**Choosing the column** matters as much as the method. Shard orders by `customer`, and "all orders for customer 7" hits one shard. But a single huge customer then makes their shard hot, and looking up one order by its ID now has to ask everyone.

## The code

All in [sharding.py](sharding.py):

- [`RangePartitioner`](sharding.py#L40-L54): `bisect` over sorted boundaries. [`shards_for_range`](sharding.py#L52-L54) returns only the overlapping run of shards.
- [`HashPartitioner`](sharding.py#L57-L68): reuses chapter 03's `stable_hash` ([line 28](sharding.py#L28) imports it). Its `shards_for_range` has to return *every* shard.
- [`ShardedTable`](sharding.py#L71-L112): stores rows by the shard-key column and reports **how many shards each operation asked**, which is the number that turns into latency and load in a real system.

## Run it

```bash
python demo.py
python demo.py --seed 7    # a different random run
python -m unittest
```

The demo is a simulation: each "database" is a dict, and instead of timing queries it counts which shards each one touches. Real output:

![Animated recording of python demo.py](../assets/demos/12-database-sharding.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: an orders table split over 4 in-memory shards; we count shards touched

[1/3] 10,000 new orders arrive (order ids keep increasing). Share of writes:
      shard key             shard 0  shard 1  shard 2  shard 3
      range on order_id          0%       0%       0%     100%
      hash on order_id          24%      25%      25%      25%
      hash on customer          44%      19%      16%      20%

[2/3] Three queries. How many of the 4 shards must each one ask?
      shard key             one order  100 orders in a row  one customer
      range on order_id             1                    1             4
      hash on order_id              1                    4             4
      hash on customer              4                    4             1

[3/3] Sharding by customer: one customer (big-corp) places 25% of orders
      rows per shard: 8,656, 3,969, 3,317, 4,058 (biggest is 1.73x the average)

RESULT: range sharding on an increasing id sent 100% of new writes to one shard; hashing
        spread them evenly but made every range query ask all 4 shards. Sharding by
        customer made customer queries cheap, until one customer made its shard hot.
```
<!-- demo-output:end -->

Read the tables as a cost sheet:

- **Range on `order_id`:** 100% of new writes landed on shard 3. The ranges were perfectly balanced when they were chosen, but new IDs are always bigger than old ones.
- **Hash on `order_id`:** writes split almost exactly 25% each, but "100 orders in a row" now asks all 4 shards instead of 1.
- **Hash on `customer`:** "one customer's orders" asks a single shard, but the customer placing 25% of all orders made their shard hold 1.73x the average, and looking up a single order by its ID has to ask every shard.

There is no free option. You pick which queries to make cheap.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`SHARDS = 8`**: twice the shards. Does that cool the hot shard under range sharding? Under customer sharding?
   <details><summary>Answer</summary>

   <!-- predict: SHARDS = 4 => SHARDS = 8 -->
   ```text
   range on order_id          0%       0%       0%       0%       0%       0%       0%     100%
   hash on customer          35%      10%       8%      10%       9%       9%       9%      10%
   rows per shard: 6,879, 2,110, 1,540, 2,030, 1,777, 1,859, 1,777, 2,028 (biggest is 2.75x the average)
   ```
   Neither. Range sharding still sends 100% of new orders to the last shard: more shards just means more idle ones. Customer sharding gets *worse* relative to the average (1.73x became 2.75x), because big-corp's quarter of all orders can't be split: it all lands on one shard however many you add, while the average shrinks. Adding machines fixes load that spreads, never a single hot key. Range queries now ask 8 shards instead of 4.
   </details>

2. **`BIG_SHARE = 0.0`**: no giant customer, just 999 ordinary ones. Is sharding by customer still a bad idea?
   <details><summary>Answer</summary>

   <!-- predict: BIG_SHARE = 0.25 => BIG_SHARE = 0.0 -->
   ```text
   hash on customer          24%      26%      23%      27%
   rows per shard: 4,824, 5,177, 4,577, 5,422 (biggest is 1.08x the average)
   ```
   No, it's a good one now: writes spread nearly as evenly as hashing on order_id, and "all orders for one customer" asks 1 shard instead of 4. The shard key wasn't the problem; the data was. That's why you look at the real distribution of a candidate key (its biggest values, not its average) before choosing it.
   </details>

## Trade-offs

| | Range | Hash | Hash on a tenant or user column |
|---|---|---|---|
| Increasing keys | All new writes on one shard | Even | Even, unless a tenant is huge |
| Range scans on the key | 1 or a few shards | Every shard | Every shard |
| Lookups by that tenant | Every shard | Every shard | 1 shard |
| Adding a shard | Split one range; only it moves | `% N` moves most keys (use chapter 03) | Same as hash |

- **Scatter-gather hurts latency, not just load.** A query that asks 4 shards waits for the *slowest* of the 4. With 100 shards, one slow shard on any query becomes common, so the tail latency of the whole system rises.
- **Cross-shard transactions and joins become hard.** A transaction that touches two shards needs a distributed protocol (two-phase commit or a saga). Choose the shard key so the transactions you care about stay inside one shard, which is often the tenant or user.
- **Secondary indexes.** A *local* index on each shard is cheap to write but makes lookups scatter. A *global* index, partitioned by the indexed column, makes lookups cheap, but every write updates two places, often asynchronously.
- **Hot tenants.** Split a huge tenant's key into sub-keys (`big-corp#0` to `big-corp#7`) to spread its writes, at the cost of scatter-gather for that tenant's reads.
- **Resharding.** Many systems create far more *logical* shards than machines (say 1,024) and move whole logical shards between machines. Then adding capacity never means rehashing every row.

## How it's done in production

- **MongoDB** supports both. Its documentation says "hashed sharding provides a more even data distribution across the sharded cluster", but with hashed keys "the mongos is more likely to perform Broadcast Operations to fulfill a given ranged query". That's the scatter-gather in part 2. It also warns that with ranged sharding on a monotonically increasing key, "the chunk with an upper bound of MaxKey receives the majority incoming writes": the hot last shard from part 1.
- **Amazon DynamoDB** hash-partitions by partition key and tells you to "design your application for uniform activity across all partition keys in the table and its secondary indexes". Each partition is designed for up to 3,000 read units and 1,000 write units per second, so a hot key is capped by one partition's limit no matter how big the table is.
- **Google's Bigtable** (2006 paper) range-partitions tables into *tablets* by row key, and splits a tablet into two smaller ones as it grows. That's range sharding with automatic splitting, which handles uneven data but not a key that always increases.

## Interview angle

1. "How would you shard a table of orders?" Start from the queries. If most queries are per customer, shard by customer and accept that order-ID lookups need a global index. If writes are the bottleneck and IDs increase, avoid range sharding on the ID. *Likely follow-up:* what about the biggest customer?
2. "Range or hash partitioning?" Range when you need efficient range scans on the key and keys aren't monotonic, or when you can split ranges automatically. Hash when you need even writes and look up by exact key. *Likely follow-up:* can you get both? Partly: hash on one part of a compound key (the user) and keep the other part (time) sorted within each shard, so one user's time-range scan stays on one shard.
3. "Your shard key is a timestamp and one shard is on fire. Why, and what do you do?" Every new row has the latest timestamp, so it lands on the last range. Hash the key, prefix it with a bucket number (`hash(id) % 16` + timestamp), or shard by something else and keep time as a secondary sort. *Likely follow-up:* what does the bucket prefix cost? A time-range query now has to ask all 16 buckets and merge their results.
4. "How do you run a query that doesn't include the shard key?" Scatter-gather to every shard and merge, or maintain a global secondary index keyed by that column. *Likely follow-up:* what does scatter-gather do to p99 latency as you add shards?
5. "How do you add a shard without downtime?" Copy the moving data while serving traffic, using dual writes or a change stream to catch up, then switch routing for that range or logical shard, then delete the old copy. Logical shards make this a move of whole units, not a rehash. *Likely follow-up:* what are logical shards? Many more shards than machines, say 1,024 on 16 servers, so growing means moving whole logical shards to new machines instead of rehashing every key.
6. "One tenant is 25% of your traffic. What now?" Give it dedicated shards, or split its key into sub-keys so its writes spread, at the cost of scatter-gather for its own reads. Also rate-limit it (chapter 01) so it can't starve the others. *Likely follow-up:* how would you know it's one tenant? Per-tenant metrics for requests and storage on each shard. Without them, a hot tenant just looks like a slow shard.
7. "A transaction must debit an account on shard A and credit one on shard B. How?" Two-phase commit (atomic, but blocking if the coordinator fails) or a saga: local transactions plus compensating actions, which is eventually consistent. Better still, avoid it by choosing a shard key that keeps related data together. *Likely follow-up:* what's the compensating action here? If the credit on shard B fails, a new transaction on shard A refunds the debit. It doesn't erase the debit, so the history shows both.
8. "Should you shard at all?" Only after cheaper options: indexes, read replicas for read-heavy load, caching (chapter 02), archiving cold data, and bigger hardware. Sharding adds permanent complexity to every query, migration and transaction. *Likely follow-up:* what tells you it's time? Writes, not reads, outgrowing one machine (replicas only help reads), or a dataset too big to back up and restore in an acceptable time.

## Red flags

What makes an interviewer mark you down on this topic:

- Range sharding on an increasing ID or timestamp.
- Choosing a shard key without listing the queries it must serve.
- Ignoring cross-shard transactions and joins.
- Sharding before trying indexes, replicas, caching and bigger machines.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Split a hot range:** turn one range shard into two, moving rows. *Hint:* `bisect.insort` the new boundary, then re-place every row with `shard_for`.
2. **A global secondary index:** look up a non-shard-key column without asking every shard. *Hint:* keep `column -> value -> set of shard numbers`, updated in `insert`.

## Go further

- MongoDB, [Hashed Sharding](https://www.mongodb.com/docs/manual/core/hashed-sharding/): even distribution, broadcast range queries, and monotonically increasing keys.
- AWS, [Best practices for designing and using partition keys effectively](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/bp-partition-key-design.html) (DynamoDB).
- Chang et al., [Bigtable](https://static.googleusercontent.com/media/research.google.com/en//archive/bigtable-osdi06.pdf) (OSDI 2006), §5: tablets and splits.
- Chapter [03 · Consistent Hashing](../03-consistent-hashing/): adding shards without moving most keys.
