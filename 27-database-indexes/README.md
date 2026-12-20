# 27 · Database indexes

> Find one row in 4 disk pages instead of 1,000, and see why the same index can cost 33 times more to keep when your IDs are random.

![Looking for key 57 in two indexes. A B-tree reads its root, then the one leaf that can hold 57. An LSM tree checks memory, skips a file its Bloom filter rules out, and reads one page of an older file. Below, pages written for 50,000 inserts: with random IDs the B-tree writes 34,106 and the LSM tree 1,460; with increasing IDs, 1,019 and 1,460](../assets/27-database-indexes.svg)

## The problem

Your `users` table has 50,000 rows, and `SELECT * FROM users WHERE id = ...` has started to feel slow. Without help, the database has only one way to answer: read every row and compare. At 50 rows to a disk page, that's 1,000 pages to find one person, and twice as many when the table doubles.

So someone adds an index, and the query is fast again. Then the questions start. Inserts got slower: why? A teammate switches the ID from a counter to a random UUID and the disk is suddenly busy all day: why? There's an index on `(country, signup_day)`, yet "who signed up last week?" still crawls: why?

All three have the same answer, and you can count it: **how many pages does the index touch?**

## How it works

A **page** is the block a disk reads or writes in one go, 8 KB by default in PostgreSQL, holding many rows. Reading one byte costs a whole page, so databases are designed around touching few pages. They also keep recently used pages in memory, in a **buffer pool**: a page found there costs no disk read. When a page in the pool is changed, it's **dirty**, and it's written back to disk later, when the pool needs the space.

An **index** is a separate, sorted copy of one or more columns, where each entry says which row it belongs to. There are two main ways to keep it sorted while rows keep arriving.

**A B-tree updates pages in place.** Keys live in sorted **leaf** pages. Above them, smaller pages say which leaf covers which keys, up to a single **root** page. To find a key, start at the root and follow one page per level. With 100 keys to a page, three levels can cover up to a million keys, so lookups stay cheap as the table grows. To insert, find the one leaf where the key belongs and change it. If the leaf is full, **split** it in two and add an entry to the page above.

That "one leaf where the key belongs" is the catch. Increasing IDs always land in the last leaf, which is in memory already. Random IDs land anywhere, so nearly every insert reads a different leaf from disk, dirties it, and pushes out another dirty leaf that must be written.

**An LSM tree (log-structured merge tree) never edits a page.** Writes collect in memory in a **memtable**. When it's full, it's sorted and written out as one new file, called a **run** here and an **SSTable** in RocksDB and Cassandra. Files are never changed. When enough pile up, they're merged into a bigger one, which is called **compaction**. Where a key falls doesn't matter, because every file is written front to back in full pages.

The catch moves to reads: a key might be in any of the files. Each file therefore keeps a **Bloom filter** ([chapter 08](../08-bloom-filter/)), a small summary in memory that can say "definitely not here", so most files are skipped without touching the disk.

**Column order.** An index on `(country, day)` is sorted by country first, and by day only *within* each country. It's a phone book: quick for "Okafor, Ada", useless for "everyone called Ada", because the Adas are spread over the whole book.

**Write amplification** is the bytes written to disk divided by the bytes you asked to write. Rewriting a 100-key page to add one key is an amplification of up to 100. **Read amplification** is the number of pages read per lookup. Every index trades one for the other.

## The code

All in [indexes.py](indexes.py). It's longer than most chapters (249 lines), because the lesson is the contrast between two structures:

- [`BufferPool`](indexes.py#L44-L72) counts disk trips. It's [chapter 02](../02-lru-cache/)'s LRU cache with one flag per page: is it dirty? A dirty page costs a write only when it's evicted ([line 65](indexes.py#L65)), so 50 changes to a page that stays in memory cost one write. Flushing writes each dirty page once without changing which page gets evicted next.
- [`BTree._insert`](indexes.py#L103-L121) walks down to the leaf, changes it, and lets splits travel back up. [`BTree._split`](indexes.py#L123-L136) halves a full page. When the split reaches the root, [`BTree.put`](indexes.py#L95-L101) adds a level: a B-tree grows at the top, which is why every leaf is always at the same depth.
- [`BTree.range`](indexes.py#L151-L167) finds the first key, then follows the links between leaves. Sorted order is what makes `BETWEEN` and `ORDER BY` cheap.
- [`LSMTree.flush`](indexes.py#L212-L227) writes the memtable as a new file. When a level holds `fanout` files, it merges them into one on the next level, oldest first, so newer values win ([line 223](indexes.py#L223)).
- [`LSMTree.get`](indexes.py#L232-L245) looks from newest to oldest and stops at the first match. [Line 237](indexes.py#L237) is where a Bloom filter saves a disk read.

## Run it

```bash
python demo.py
python -m unittest
```

The demo builds both indexes for 50,000 generated users with a fixed seed, and counts every page. Real output:

![Animated recording of python demo.py](../assets/demos/27-database-indexes.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: 50,000 generated users; disk pages are counted, not really read

[1/4] Find one user by ID, with nothing in memory yet
      no index: read the whole table              1,000 pages
      B-tree index: 3 levels, then the row          4 pages

[2/4] Build the index one insert at a time, with room for 75 pages in memory
      pages written to disk       random IDs   increasing IDs
      B-tree                          34,106            1,019
      LSM tree                         1,460            1,460
      The B-tree has 744 pages. With random IDs, each was written 45.8 times on average.

[3/4] Then read: disk pages per lookup, 5,000 lookups of each kind
                                       ID exists   ID missing
      B-tree                                0.91         0.91
      LSM tree, 5 files                     0.87         0.03
      LSM tree, no Bloom filters            1.75         2.90

[4/4] Column order: who signed up in one week? (index pages read)
      index (country, day): week in one country       3 pages     46 users
      index (country, day): week in any country     736 pages    970 users
      index (day, country): week in any country      18 pages    970 users

RESULT: an index found one row in 4 pages instead of 1,000.
        Random IDs made the B-tree write 33.5x as many pages as increasing IDs, and
        23.4x as many as an LSM tree. The same week cost 18 or 736 index pages,
        depending only on which column the index puts first.
```
<!-- demo-output:end -->

What to notice:

- **Part 1: 4 pages instead of 1,000.** Three to walk down the tree, one to fetch the row itself. The pool started empty; in practice the upper levels are nearly always in memory, so it's closer to 2.
- **Part 2: the ID you choose decides the write cost.** Into the B-tree, random IDs wrote 34,106 pages and increasing IDs 1,019. Memory held only 75 pages of an index that grew to 744, so most random inserts had to fetch their leaf from disk and push out another that had changed. The LSM tree wrote 1,460 pages for both, because it sorts before it writes.
- **Increasing IDs aren't perfect here.** They gave 1,019 pages instead of 744, because each split leaves a half-full page that never gets another key. PostgreSQL avoids most of that waste: when an index grows at its right-hand end, it fills leaf pages to 90% by default.
- **Part 3: Bloom filters are what make LSM reads work.** Without them, a missing ID cost 2.90 pages, because nearly every file had to be checked. With them, 0.03. They aren't free: at a 1% error rate they take about 10 bits of memory per key, 59 KB here. The B-tree's 0.91 is the same for both kinds of lookup, since it must read the leaf to know that a key isn't there.
- **Part 4: same data, same question, 18 pages or 736.** With `country` first, the week is scattered over 20 countries, so every leaf of the index was read. With `day` first it's one short stretch. But `(country, day)` was perfect for one country's week: 3 pages. Neither order is wrong; each one suits different questions.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`POOL = 1_000`**: give the index enough memory to hold every page. What happens to the 33x penalty for random IDs?
   <details><summary>Answer</summary>

   <!-- predict: POOL = 75  => POOL = 1_000  -->
   ```text
   pages written to disk       random IDs   increasing IDs
   B-tree                             744            1,019
   LSM tree                         1,460            1,460
   ```
   It's gone. Every leaf stays in memory, so each is written once at the end, and random IDs even come out ahead, because they fill pages better. The B-tree also beats the LSM tree, which rewrites keys every time it merges. This is why random UUIDs seem harmless in testing and hurt in production: the trouble starts on the day the index outgrows memory.
   </details>

2. **`FANOUT = 10`**: let 10 files pile up before merging them, instead of 4. What gets cheaper, and what gets dearer?
   <details><summary>Answer</summary>

   <!-- predict: FANOUT = 4  => FANOUT = 10  -->
   ```text
   LSM tree                         1,000            1,000
   LSM tree, 5 files                     0.87         0.05
   LSM tree, no Bloom filters            2.47         4.27
   ```
   Writes fell from 1,460 pages to 1,000, because each key is merged fewer times. Reads without filters got worse, 2.90 to 4.27 pages for a missing ID: there are still 5 files, but now they're all the same size, so a key is equally likely to be in any of them. This is the main dial on an LSM database: merge less and writes are cheap, merge more and reads are.
   </details>

3. **`ROWS = 5_000`**: ten times fewer users. How much cheaper is a lookup through the index?
   <details><summary>Answer</summary>

   <!-- predict: ROWS = 50_000 => ROWS = 5_000 -->
   ```text
   no index: read the whole table                100 pages
   B-tree index: 2 levels, then the row          3 pages
   ```
   One page. The scan got ten times cheaper, the index lookup went from 4 pages to 3. Read it the other way round: when a table grows ten times, a scan costs ten times more and a B-tree lookup costs at most about one page more. That's what "logarithmic" buys you.
   </details>

## Trade-offs

| | No index | B-tree | LSM tree |
|---|---|---|---|
| **Find one row** | Reads the whole table | One page per level, then the row | About one page with Bloom filters; several without |
| **Read a range in order** | Reads everything, then sorts | Cheap: neighbouring leaves | Must merge every file; Bloom filters don't help |
| **Insert a random key** | Cheap: append | One leaf read and, later, written | Cheap: memory now, sorted files later |
| **Main cost** | Reads | Random writes once it outgrows memory | Background merging, and extra space until it runs |
| **Good fit** | Tiny tables, or queries that need most rows | Most applications: read often, updated in place | Write-heavy: events, metrics, messages |

- **Every index is a tax on writes.** Each insert must update every index on the table, so five indexes mean five trees to keep. Add one for a query you run, and drop the ones nothing uses.
- **An index only helps when it's selective.** If a query matches half the table, hopping from index to row for each match reads more pages than scanning. The database's planner knows this, and may rightly ignore your index.
- **What this chapter leaves out:** the write-ahead log ([chapter 11](../11-write-ahead-log/)), several users changing a page at once, deletes (a challenge below), hash and full-text indexes ([chapter 22](../22-search-inverted-index/)), and the difference between random and sequential disk access, which favours the LSM tree further.

## How it's done in production

- **PostgreSQL** describes its B-tree indexes as "multi-level tree structures" in which "typically, over 99% of all pages are leaf pages". That's why the upper levels fit in memory so easily. All its indexes are secondary: separate from the table, so an ordinary index scan fetches from both. An **index-only scan** skips the table when the index already holds every column the query needs.
- **Column order in PostgreSQL** follows part 4: a multicolumn B-tree is "most efficient when there are constraints on the leading (leftmost) columns". Version 18's docs describe an exception called **skip scan**, which runs one search per value of the leading column. It's generally chosen only when that column has few distinct values. The same page advises using multicolumn indexes "sparingly".
- **UUIDs:** the standard, RFC 9562, says versions that aren't time-ordered, such as UUIDv4, "have poor database-index locality", and that the effects on B-trees "can be dramatic". UUIDv7 starts with a timestamp to fix this. The RFC puts the real-world difference at "one order of magnitude or more", in line with the 33x here.
- **RocksDB** is an LSM tree. Its tuning guide defines write amplification, read amplification and space amplification, and works through an example where level-style compaction writes every byte about 33 times. Another style, universal compaction, is "intended to decrease write amplification", at the price of space and possibly reads. Its Bloom filters use 10 bits per key for about 1% false positives, the same sums as chapter 08.
- **Cassandra** writes to a commit log and a memtable, flushes to immutable SSTables, and merges them by compaction. Its docs say plainly that each write is "re-written multiple times", and that it relies on Bloom filters to balance its reads.

## Interview angle

1. "A query is slow. What do you check first?" Whether it's scanning the whole table: look at the query plan (`EXPLAIN`), then index the column in the `WHERE` clause. Here that's 4 pages instead of 1,000. *Likely follow-up:* you added the index and it isn't used; why? The query may match too many rows, filter on a column that isn't first in the index, or wrap the column in a function.
2. "How does a B-tree index work?" Sorted pages in a shallow tree; one page per level; about three or four levels for millions of rows. *Likely follow-up:* why not a binary tree? Two children per node means about 16 levels for 50,000 keys, each a possible disk read. A hundred keys per page keeps it to 3.
3. "What's the downside of adding an index?" Every insert, and every update to the indexed column, must maintain it, and it takes disk and memory. *Likely follow-up:* how do you find ones to drop? Databases record how often each index is used; unused ones are pure cost.
4. "UUID or auto-increment for the primary key?" Random UUIDs wrote 33x more pages once the index outgrew memory. UUIDv7 or another time-ordered ID keeps inserts together and still needs no central counter. *Likely follow-up:* any downside to ordered IDs? They reveal creation order, and on a range-sharded database they send every insert to one shard ([chapter 12](../12-database-sharding/)).
5. "You have an index on (a, b). Which queries can use it?" Those that filter on `a`, or on `a` and `b`. Filtering on `b` alone read 736 pages here instead of 18. *Likely follow-up:* which column goes first? The ones compared with `=`, then the one used for a range or a sort.
6. "B-tree or LSM tree?" Read-heavy with updates in place: B-tree. Write-heavy, especially with random keys: LSM. *Likely follow-up:* what does an LSM tree cost you? Compaction in the background, several files per read, and slower range scans.
7. "How does an LSM tree avoid checking every file on a read?" A Bloom filter per file: a missing key cost 0.03 pages with them and 2.90 without. *Likely follow-up:* do they help range queries? No. A filter answers "is this exact key here?", not "is anything between these two?".
8. "What's a covering index?" One that holds every column a query needs, so the table is never read. *Likely follow-up:* why not cover everything? The index gets wider, fewer entries fit on a page, and every write costs more.

## Red flags

- **"Just index every column."** Each index is written on every insert, and single-column indexes don't replace one well-ordered pair.
- **Calling an index free because reads got faster.** Name the write cost before the interviewer does.
- **Choosing random UUIDs without mentioning the index.** Nothing goes wrong in testing, where the whole index fits in memory.
- **"LSM trees are faster."** For writes that outgrow memory, yes. With the whole index in memory, the B-tree here wrote half as many pages.

## Challenges

Build these yourself in the chapter's code, then run `python challenges.py`. Its tests fail until each challenge works, and pass when you've got it.

1. **Deleting from files you can't edit:** add `LSMTree.delete(key)`. The old value sits in a file that must never change, so how do you make it disappear? *Hint:* write something. A special "deleted" value, called a **tombstone**, is newer than every old value. Make sure `get` stops at it instead of returning it.
2. **A range from many files:** add `LSMTree.range(low, high)`, matching `BTree.range` exactly. *Hint:* take the matching slice of each file with `bisect_left`, oldest file first, so newer values replace older ones. Count only the pages the slices touch.

## Go further

- PostgreSQL 18, [B-Tree Indexes](https://www.postgresql.org/docs/18/btree.html), [Multicolumn Indexes](https://www.postgresql.org/docs/18/indexes-multicolumn.html) and [Index-Only Scans and Covering Indexes](https://www.postgresql.org/docs/18/indexes-index-only-scans.html): structure, column order and skip scan. The 90% fill is `fillfactor` in [CREATE INDEX](https://www.postgresql.org/docs/18/sql-createindex.html), and the 8 KB page is in [Database Page Layout](https://www.postgresql.org/docs/18/storage-page-layout.html).
- [RFC 9562: Universally Unique IDentifiers](https://www.rfc-editor.org/rfc/rfc9562.html): why UUIDv7 exists (section 2.1) and index locality (section 6.11).
- RocksDB, [Tuning Guide](https://github.com/facebook/rocksdb/wiki/RocksDB-Tuning-Guide): the three amplification factors, with worked sums.
- Apache Cassandra, [Storage Engine](https://cassandra.apache.org/doc/latest/cassandra/architecture/storage-engine.html): commit log, memtables and SSTables.
- Bayer and McCreight, [Organization and maintenance of large ordered indexes](https://doi.org/10.1007/BF00288683), Acta Informatica, 1972: the paper that introduced the B-tree.
- O'Neil, Cheng, Gawlick and O'Neil, [The log-structured merge-tree (LSM-tree)](https://doi.org/10.1007/s002360050048), Acta Informatica, 1996.
