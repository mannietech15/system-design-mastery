# The 4-week study plan

Chapters 01 to 24 in 4 weeks: one chapter a day for six days, then a full mock interview on day 7. Each week ends with a 45-minute mock interview, and every mock is placed after the chapters it draws on.

**Track your progress.** Fork the repo, then tick the boxes in your fork as you go: open this file on GitHub, click the pencil, change `[ ]` to `[x]` and commit. Your fork becomes a record of what you've studied.

## Every day, about 1 to 2 hours

1. **Read** the chapter README down to "Run it".
2. **Run** `python demo.py` and read "what to notice".
3. **Predict, then run.** Change one constant in `demo.py`, guess the new output, then run it again. This step is where most of the learning happens.
4. **Test.** Run `python -m unittest`, then read the test that states the chapter's main property.
5. **Build** one challenge: open `challenges.py`, build the feature, and run `python challenges.py` until it passes. Do the second one if you have time.
6. **Answer out loud.** Answer the chapter's 8 interview questions before reading the hints, then run `python quiz.py NN` from the repo root (for example `python quiz.py 03`).

Then review your [flashcards](#flashcards) for the day: about 10 minutes.

## Week 1: Handling traffic

- [ ] **Day 1: [01 Rate Limiter](01-rate-limiter/).** Why a token bucket allows a burst that a sliding window refuses, and which one you'd pick.
- [ ] **Day 2: [02 LRU Cache](02-lru-cache/).** How a hash map plus a doubly linked list gives O(1) get and put, and why a small cache serves so many requests.
- [ ] **Day 3: [03 Consistent Hashing](03-consistent-hashing/).** Why `hash % N` moves most keys when you add a server, and how a hash ring with virtual nodes moves few.
- [ ] **Day 4: [04 Load Balancer](04-load-balancer/).** Round robin against least connections around one slow server, and why health checks always lag a little.
- [ ] **Day 5: [05 URL Shortener](05-url-shortener/).** Base62 codes, and why sequential codes let an attacker find every link. (It imports chapter 02's cache.)
- [ ] **Day 6: [13 Idempotency Keys & Retries](13-idempotency-and-retries/).** How a lost reply charges a customer twice, and how idempotency keys and jitter stop it.
- [ ] **Day 7: mock interview, [Design a rate limiter](interviews/01-rate-limiter.md).** Read only the prompt, set a 45-minute timer and design it out loud. Then compare with the walkthrough.

## Week 2: Storing and finding data at scale

- [ ] **Day 8: [12 Database Sharding](12-database-sharding/).** Why range sharding on increasing IDs sends every new write to one shard, and what hash sharding costs you instead.
- [ ] **Day 9: [20 Caching Strategies](20-caching-strategies/).** Cache-aside against write-through, and how single-flight and XFetch stop a stampede on a hot key.
- [ ] **Day 10: [21 CDN & Edge Caching](21-cdn-edge-caching/).** What an edge cache saves the origin, what ETags save, and how a bad cache key wrecks the hit rate.
- [ ] **Day 11: [08 Bloom Filter](08-bloom-filter/).** How a few kilobytes answer "definitely not here" with no false negatives, and what overfilling does.
- [ ] **Day 12: [16 Geohashing](16-geohashing/).** Why two close points can share no prefix, and why a nearby search must check the neighbouring cells.
- [ ] **Day 13: [22 Inverted Index & Search](22-search-inverted-index/).** How postings lists avoid scanning every document, and why BM25 ranks better than counting matches.
- [ ] **Day 14: mock interview, [Design TinyURL](interviews/02-url-shortener.md).** It draws on chapters 05, 02, 12, 01, 20 and 21, which you've now run. Afterwards, run [Design 01: URL shortener](designs/01-url-shortener/) to watch the core of your answer work as one service.

## Week 3: Never losing a write

- [ ] **Day 15: [06 Message Queue](06-message-queue/).** At-least-once delivery, why a crashed worker causes duplicates, and where poison messages go.
- [ ] **Day 16: [07 Circuit Breaker](07-circuit-breaker/).** How a breaker turns slow timeouts into instant failures, and why it trips after the outage starts.
- [ ] **Day 17: [11 Write-Ahead Log](11-write-ahead-log/).** Why an acknowledged write survives a crash, and how recovery tells a torn write from corruption.
- [ ] **Day 18: [14 Event Sourcing](14-event-sourcing/).** Rebuilding state from events, and how a version check stops two servers overdrawing an account.
- [ ] **Day 19: [19 Database Replication](19-database-replication/).** Stale reads from replicas, and which confirmed writes async and semi-sync failover can lose.
- [ ] **Day 20: [23 Stream Processing & Windowing](23-stream-windowing/).** Event time against arrival time, watermarks, and allowed lateness.
- [ ] **Day 21: two mock interviews,** [Design nearby drivers](interviews/07-nearby-drivers.md) and [Design a chat app](interviews/10-chat-app.md). Do one in the morning and one later, each against the clock. Afterwards, run [Design 02: chat app](designs/02-chat-app/) to watch the chat answer's ordering, retries and delivery hold up under failures.

## Week 4: Coordinating many machines

- [ ] **Day 22: [09 Distributed Lock](09-distributed-lock/).** Why a paused client can corrupt data even when the lock service works, and how fencing tokens stop it.
- [ ] **Day 23: [10 Leader Election](10-leader-election/).** Terms and majorities, why a partition can briefly leave two nodes believing they lead, and why timeouts are randomized.
- [ ] **Day 24: [15 Gossip Protocol](15-gossip-protocol/).** How an update reaches thousands of nodes in a few rounds, even with message loss and dead nodes.
- [ ] **Day 25: [17 Merkle Trees](17-merkle-trees/).** How a few hash comparisons find the differences between two large datasets, and the shortcut that lets a forgery match.
- [ ] **Day 26: [18 Raft Consensus](18-raft-consensus/).** Log replication, and the voting rule that keeps a committed write from being lost. (It builds on chapter 10.)
- [ ] **Day 27: [24 Distributed Tracing](24-distributed-tracing/).** Spans, the critical path, `traceparent`, and head sampling against tail sampling.
- [ ] **Day 28: two mock interviews,** [Design a payment system](interviews/05-payment-system.md) and [Design a key-value store](interviews/04-key-value-store.md). Afterwards, run [Design 03: payment system](designs/03-payment-system/) to watch the payment answer's idempotency keys, ledger and reconciliation hold up under lost replies and crashes.

## After the 4 weeks

- [ ] The other four mock interviews, now that you've run every chapter they use: [distributed cache](interviews/03-distributed-cache.md), [notification service](interviews/06-notification-service.md), [job scheduler](interviews/08-job-scheduler.md) and [coordination service](interviews/09-coordination-service.md).
- [ ] [25 Authorization](25-authorization/): why a valid login isn't permission, and why random IDs hide data without protecting it.
- [ ] [26 Capacity Estimation](26-capacity-estimation/): turning "100 million a month" into servers with Little's Law, and why latency bends near 100% busy. Every mock interview opens with an estimate, so read it before your next one. New chapters are added to this list as they're published.
- [ ] The [news feed mock interview](interviews/11-news-feed.md), now that chapter 26 is done, then [Design 04: news feed](designs/04-news-feed/): "design Twitter's timeline" run three ways, push, pull and the hybrid, on the same traffic. Change one constant and watch the cost move between writes and reads.
- [ ] The full quiz, a few times: `python quiz.py` asks 10 random questions across all chapters.
- [ ] The second challenge in every chapter where you only did one.
- [ ] The night before your interview: [CHEATSHEET.md](CHEATSHEET.md).

Short on time? The README's [How to study](README.md#how-to-study) section has a two-week route and three focused tracks.

## Flashcards

[`flashcards/system-design-mastery.tsv`](flashcards/system-design-mastery.tsv) holds all 208 interview questions from the chapters as an [Anki](https://apps.ankiweb.net/) deck. Anki is a free flashcard app that shows you each card again just before you'd forget it, which is a technique called **spaced repetition**. Each card has the question on the front and the answer hint on the back, plus the follow-up you'll likely get next.

To import it:

1. Download the file: open it on GitHub, then click the download button (Download raw file).
2. In Anki (version 2.1.54 or later), choose **File**, then **Import**, and pick the file. The file tells Anki its layout, so the deck ("System Design Mastery"), the columns and the tags are filled in for you. Click **Import**.

Every card is tagged with its chapter (`ch01` to `ch24`). To study only this week's chapters, use Anki's **Custom Study** with those tags, or make a filtered deck from a search such as `tag:ch03 or tag:ch12`.

The deck is generated from the chapter READMEs by `python scripts/make_flashcards.py`, and a test fails if they ever drift apart, so the cards always match the chapters.
