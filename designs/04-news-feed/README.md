# Design 04 · News Feed

"Design Twitter's home timeline" (or Instagram's feed, or Facebook's) is a classic system design interview question. The core is one decision: do you copy each post into every follower's timeline when it's posted, or build each timeline when it's read? Both answers break, in opposite directions, and the reason is the celebrity with millions of followers. This design runs both, then the hybrid that real systems use, on the same traffic.

It's the runnable companion to the [news feed mock interview](../../interviews/11-news-feed.md). Read that for the full 45-minute answer (requirements, estimates, API, follow-ups); run this to see the core of it work.

## The design

![A post is appended to its author's post list, the source of truth. Authors with 1,000 followers or fewer get fan-out jobs on a queue, and workers copy the post into each active follower's cached timeline. A reader gets their cached timeline merged with the newest posts of followed authors who have more than 1,000 followers, pulled at read time.](../../assets/designs/04-news-feed.svg)

A user's **timeline** is the newest posts from everyone they follow. There are two ways to build it:

- **Fan-out on write ("push"):** when someone posts, copy the post into the timeline of every follower. Reading is then one lookup. But a post from someone with 9,612 followers is 9,612 writes, and every one of them has to finish before that post shows up everywhere.
- **Fan-out on read ("pull"):** store each post once, in its author's list. When someone reads, fetch the newest posts of everyone they follow and merge them. Posting is cheap, but every read queries every followed author, and reads are far more common than posts.

The **hybrid** picks per author: push for the many authors with few followers, pull for the few with very many. Each reader merges a small, cached timeline with a few celebrities' lists.

Two more ideas make it work:

- **The post lists are the truth; timelines are a cache.** That means a timeline can be thrown away and rebuilt from the post lists at any time.
- **So only active users keep one.** Timelines live in a size-limited cache. Fan-out skips users who aren't in it, and a returning user's timeline is rebuilt on their first read.

## Built from two chapters

Nothing here is re-implemented. Each part is imported, unchanged, from the chapter that teaches it:

| Part | Chapter | Its job in this design |
|---|---|---|
| Fan-out jobs | [06](../../06-message-queue/) | One job per 100 followers of each pushed post. Workers take them oldest first, write, and only then ack |
| Timeline cache | [02](../../02-lru-cache/) | Holds timelines for the 2,000 most recent readers; fan-out writes only to those, and evicts the least recent reader to make room |

The follow graph, the push or pull choice, the merge and the rebuild are this design's own code, because they are the design.

## The code

All in [feed_service.py](feed_service.py), 142 lines:

- [Lines 35 to 39](feed_service.py#L36-L40) put the two chapter folders on the import path and import them. If a chapter fixes a bug, this design gets the fix too.
- [`post`](feed_service.py#L88-L98) appends to the author's list, which is always the only write the post needs. Then, unless the author is pulled, it queues one fan-out job per chunk of 100 followers, so many workers can share one big fan-out.
- [`run_fanout`](feed_service.py#L100-L121) copies the post into each follower's cached timeline. A follower with no cached timeline is skipped. A post that's already there (because a rebuild or a retried job added it) isn't added twice, which is what makes acking after the writes safe.
- [`read`](feed_service.py#L126-L137) gets the cached timeline, or rebuilds it from the pushed authors' lists on a miss, then merges in the newest posts of every followed author who is pulled.
- Fan-out writes through a second reference to each cached list ([line 71](feed_service.py#L77)), never through chapter 02's `get`. A delivery isn't a visit: counting it as one would keep every celebrity follower's timeline in the cache forever.

## Run it

```bash
python demo.py
python -m unittest
```

The demo is a simulation: 10,000 users in one process, a follow graph where a few users are followed by almost everyone (picked by popularity, from a seed), and 120 simulated seconds of traffic. 5% of posts come from the 5 most followed users. When traffic stops, the workers keep going at the same rate until the queue is empty, so every pushed post's lag is measured. Real output:

![Animated recording of python demo.py](../../assets/demos/designs/04-news-feed.svg)

The same output as text:

<!-- demo-output:start -->
```text
SIMULATION: 10,000 users in one process; seeded traffic, 1 step = 1 simulated second

[1/3] Each user follows up to 30 others, picked by popularity. Followers:
      median user 6, most followed 9,612. One post from them is 97 fan-out jobs of 100 followers.
      120 s of traffic: 20 posts and 200 reads a second; workers finish 40 jobs a second.

[2/3] The same traffic, three ways. Lag: seconds until every follower has the post.
      strategy                 timeline  lists read   jobs left  median lag  worst lag
                                 writes    per read  at the end
      push to everyone           68,702         6.6       6,307        87 s      158 s
      pull everything                 0        25.5           0         0 s        0 s
      hybrid: pull > 1,000        6,822        12.4           0         0 s        0 s

[3/3] Once the queues drain, all three show the same timeline to 10,000 of 10,000 users.
      Only 2,000 timelines stay in memory (chapter 02's LRU). Push skipped 734,278 deliveries
      to users who hadn't read lately, and rebuilt the timeline on the 26% of reads that missed.

RESULT: the worst lag was 158 s pushing to everyone, 0 s with the hybrid, which made
        10% of push's timeline writes and 49% of pull's list reads.
        All three showed the same timeline to 10,000 of 10,000 users.
```
<!-- demo-output:end -->

What to notice:

- **Push fell behind and never caught up.** The most followed user's posts were 97 jobs each, more than the workers could finish. 6,307 jobs were still queued when traffic stopped, and the median post took 87 s to reach every follower, ordinary posts included: they waited in the same queue, behind the celebrities' jobs.
- **Pull had no lag, but read 25.5 post lists per timeline read.** At 200 reads a second, that's about 5,100 queries a second just to show timelines.
- **The hybrid got the good half of each.** It made 10% of push's timeline writes and 49% of pull's list reads, with no lag: every pushed post reached every follower within the same simulated second.
- **All three gave the same answer.** Once the queue drained, every user saw the same timeline under push, pull and the hybrid: 10,000 of 10,000. That's the point of treating timelines as a cache. How you build them is a performance choice, not a correctness one.
- **The cache did real work.** Push skipped 734,278 deliveries to users who hadn't read lately. 26% of reads missed and paid for a rebuild instead.

## Predict, then run

Change one line in [demo.py](demo.py), write down what you expect, then run it. Each answer quotes the real output, and CI re-runs every experiment, so the answers can't go stale.

1. **`CELEBRITY_SHARE = 0.0`**: the 5 most followed users stop posting more than anyone else. What happens to push's lag?
   <details><summary>Answer</summary>

   <!-- predict: CELEBRITY_SHARE = 0.05 => CELEBRITY_SHARE = 0.0 -->
   ```text
   push to everyone           13,986         6.6           3         0 s        2 s
   ```
   The worst lag falls from 158 s to 2 s, and only 3 jobs are left at the end. The celebrities were 5% of the posts and almost all of the backlog. Most authors have a handful of followers, so pushing their posts is cheap. That's why the hybrid only needs to pull a few authors.
   </details>

2. **`PULL_ABOVE = 100`**: the hybrid pulls every author with more than 100 followers instead of 1,000. Cheaper or dearer?
   <details><summary>Answer</summary>

   <!-- predict: PULL_ABOVE = 1_000 => PULL_ABOVE = 100 -->
   ```text
   hybrid: pull > 100          4,107        17.9           0         0 s        0 s
   ```
   Both, depending on which side you count. Timeline writes fell from 6,822 to 4,107, but list reads per timeline read rose from 12.4 to 17.9, because every reader now pulls more authors. The threshold moves cost between writes and reads; the right value depends on how often people post compared with how often they read.
   </details>

3. **`CACHED = 10_000`**: room in the cache for every user's timeline. Does push stop skipping deliveries?
   <details><summary>Answer</summary>

   <!-- predict: CACHED = 2_000 => CACHED = 10_000 -->
   ```text
   push to everyone          267,135         5.1       6,307        87 s      158 s
   Only 10,000 timelines stay in memory (chapter 02's LRU). Push skipped 544,826 deliveries
   ```
   No: it still skipped 544,826. A timeline is only created when its user reads, and in these 120 seconds of skewed traffic only 4,779 of the 10,000 users read at all. Push's writes nearly quadrupled, to 267,135, for timelines that users had read at least once, and its lag didn't change at all: the queue, not the cache, was the bottleneck.
   </details>

## How it's done in production

- **Yahoo's "Feeding Frenzy"** (Silberstein, Terrace, Cooper and Ramakrishnan, SIGMOD 2010) measured push, pull and a hybrid on Yahoo's own database. It found "the best performance results from selectively materializing each consumer's feed: events from high-rate producers are retrieved at query time, while events from lower-rate producers are materialized in advance", and showed that the global cost is minimized by deciding "about each producer/consumer pair, based on the ratio between a given producer's update rate" and "a given consumer's view rate". This design uses a simpler rule, follower count per author; the paper's rule is per pair and uses rates, and, in the paper's words, "Hybrid does mostly push when query rate is high": a reader who checks their feed constantly gets more pushed.
- **Skew is the whole problem.** The same paper notes that "fanouts and update rates have high skew across producers", gives the example of a celebrity whose every update "is propagated to over 4.6 million followers (as of March 2010)", and reports that Facebook "reportedly employs different feed materialization strategies for wide-fanout users like bands and politicians". It also cites Digg, whose materialized feeds grew stored data "from tens of GB to 3 TB": precomputing timelines trades storage for read speed.

## What this design leaves out

Each of these is a good interview follow-up:

- **Ranking.** Real feeds aren't strictly newest first; a ranking model scores candidate posts. The candidates still come from push, pull or both, so this design is the first stage of a ranked feed.
- **Unfollows and deletes.** A pushed post sits in many timelines. Deleting it means another fan-out, or filtering at read time against the post lists, which are the truth.
- **Sharding.** One machine can't hold every timeline. Timelines are sharded by user ([chapter 12](../../12-database-sharding/)), with consistent hashing to add servers ([chapter 03](../../03-consistent-hashing/)).
- **Sizing it.** How many fan-out workers and how much cache memory? Start from the posts and reads per second, as in [chapter 26](../../26-capacity-estimation/).

## Go further

- Silberstein, Terrace, Cooper and Ramakrishnan, [Feeding Frenzy: Selectively Materializing Users' Event Feeds](http://jeffterrace.com/docs/feeding-frenzy-sigmod10-web.pdf) (SIGMOD 2010): the cost model and the per-pair push or pull decision.
- [Chapter 06](../../06-message-queue/) and [chapter 02](../../02-lru-cache/): the two parts this design imports.
