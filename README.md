![system-design-mastery](assets/banner.svg)

[![CI](https://github.com/mannietech15/system-design-mastery/actions/workflows/ci.yml/badge.svg)](https://github.com/mannietech15/system-design-mastery/actions/workflows/ci.yml)

**Most system design resources tell you how things work. This one lets you run them.**

28 core system design concepts, each as roughly 150 lines of readable Python that you run with one command, and that **shows you the idea working**: the double charge an idempotency key prevents, the 80% of keys that move when you add a server to `hash % N`, the committed write a Raft cluster refuses to lose. Each chapter then tells you what real systems do differently, and what interviewers will ask you about it.

- **Runnable, not just readable.** `python demo.py` prints the concept happening. No frameworks, no `pip install`: Python 3.11+ standard library only.
- **Every number is real.** CI checks each README's output against a fresh run on Linux and Windows on every push, and on macOS daily. Nothing is typed by hand.
- **Built for interviews.** 224 interview questions (8 per chapter), each with an answer hint and the follow-up you'll likely get next, plus 11 full mock interviews, a 112-question terminal quiz, a [4-week study plan](STUDY_PLAN.md) and the questions as [Anki flashcards](STUDY_PLAN.md#flashcards).
- **Sourced.** Every claim about Redis, Stripe, Cassandra, AWS, Raft and the rest links to a primary source: official docs, the original paper, or the engineering blog.
- **Tested.** 550 unit tests, including property tests ("a hash ring only moves keys to the new node") and chaos tests ("no two Raft nodes ever apply different commands").

> Preparing for an interview, now or one day? Star the repo so it's one click away the week before yours. It also helps the next person preparing find it.

## Start in 30 seconds

```bash
git clone https://github.com/mannietech15/system-design-mastery.git
cd system-design-mastery/03-consistent-hashing
python demo.py          # watch it work
python -m unittest      # see what it guarantees
```

![Animated recording of chapter 03's demo](assets/demos/03-consistent-hashing.svg)

That's chapter 03's real output: adding a server moves 80% of keys with `hash % N` and 17% with a hash ring. Then read that chapter's README.

No Python on this machine? Open the repo in your browser instead, with Python ready (needs a GitHub account):

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/mannietech15/system-design-mastery)

Then run `cd 03-consistent-hashing && python demo.py` in its terminal.

**Have an hour?** [START_HERE.md](START_HERE.md) is a guided first hour: four demos, and a question to answer before each one, so you find out what you actually expected.

## The chapters

### Part 1 · Handling traffic

| # | Chapter | What the demo proves |
|---|---|---|
| 01 | [Rate Limiter](01-rate-limiter/) | Both algorithms cut a 30-request burst to 10, then disagree: the token bucket allows 9 more in the next half second, the sliding window allows 0 |
| 04 | [Load Balancer](04-load-balancer/) | Least connections cuts average request time from 4.67 to 2.80 ticks around one slow server; health checks let 2 requests hit a dead one first |
| 07 | [Circuit Breaker](07-circuit-breaker/) | Turns 73 two-second timeouts into instant failures, saving 146 s of waiting, yet trips 2.4 s *after* the outage, for a reason you need to know |
| 13 | [Idempotency Keys & Retries](13-idempotency-and-retries/) | Lost replies charge 181 customers twice without idempotency keys and none with them; jitter cuts a 1,000-request retry spike to 165 |
| 24 | [Distributed Tracing](24-distributed-tracing/) | Halving a service off the critical path saves 0 ms, on it 29 ms; one service dropping `traceparent` splits a trace in two; head sampling keeps 4 of 34 failures, tail sampling all 34 |

### Part 2 · Storing and finding data at scale

| # | Chapter | What the demo proves |
|---|---|---|
| 02 | [LRU Cache](02-lru-cache/) | A cache holding 1% of the keys serves 21% of requests; 20% of the keys serves 69% |
| 03 | [Consistent Hashing](03-consistent-hashing/) | Adding a 5th server moves 80% of keys with `hash % N` and 17% with a hash ring, and shows why Python's `hash()` breaks it |
| 05 | [URL Shortener](05-url-shortener/) | From one known sequential code, an attacker finds all 999 other links; 10,000 guesses at random codes find 0 |
| 20 | [Caching Strategies](20-caching-strategies/) | Cache-aside hit 65.8% against write-through's 95.0%; a hot key's stampede of about 41 database loads drops to 1 with single-flight or XFetch |
| 21 | [CDN & Edge Caching](21-cdn-edge-caching/) | Origin requests fell from 50,000 to 10,565 and latency from 170 to 52 ms; ETags cut origin bytes from 528 to 161 MB; a raw cache key cut hits from 79% to 34% |
| 08 | [Bloom Filter](08-bloom-filter/) | 23.4 KB answers "definitely not here" for 99% of missing keys with zero false negatives; overfilled 5x, it's wrong 83% of the time |
| 27 | [Database Indexes](27-database-indexes/) | A B-tree finds one row in 4 disk pages instead of 1,000; random IDs make it write 34,106 pages where increasing IDs write 1,019, and an LSM tree writes 1,460 for both |
| 12 | [Database Sharding](12-database-sharding/) | Range sharding on increasing IDs sends 100% of new writes to one shard; hashing fixes that but makes every range query ask all shards |
| 16 | [Geohashing](16-geohashing/) | Two points 69 m apart share no prefix; searching 9 cells checks 454 shops instead of 50,000, while skipping the neighbours misses 52% |
| 22 | [Inverted Index & Search](22-search-inverted-index/) | A rare-word query checks 405 postings instead of 50,000 titles with identical results; counting matches ranks a keyword-stuffed listing first, BM25 ranks it last |

### Part 3 · Never losing a write

| # | Chapter | What the demo proves |
|---|---|---|
| 06 | [Message Queue](06-message-queue/) | A worker crash causes 2 duplicate deliveries, a zombie worker's stale acknowledgement is refused, and a poison message reaches the dead-letter queue |
| 11 | [Write-Ahead Log](11-write-ahead-log/) | Every acknowledged write survives a crash, a half-written record is cut off safely, and damage mid-log stops start-up instead of deleting 6 good records |
| 28 | [Transactions & Isolation](28-transactions-and-isolation/) | Two people buy the last of 10 seats and snapshot isolation sells 11; of 86 ways to overlap two transactions, read committed gets 57 wrong, snapshot 36 and serializable 0, for 1.6% of payments run twice |
| 14 | [Event Sourcing](14-event-sourcing/) | Two servers overdraw an account to -50 without a version check; with one, the second withdrawal is re-decided and refused |
| 19 | [Database Replication](19-database-replication/) | Reading 50 ms after a write, 101 of 200 users saw stale data on a replica; async failover lost 3 confirmed writes, semi-sync 27 when its acking replica died too |
| 23 | [Stream Processing & Windowing](23-stream-windowing/) | Counting by arrival time puts 3,148 taps in the wrong minute; a 30 s watermark makes first results 96.7% complete, and allowed lateness makes every count exact |

### Part 4 · Coordinating many machines

| # | Chapter | What the demo proves |
|---|---|---|
| 09 | [Distributed Lock](09-distributed-lock/) | A client paused past its lease overwrites newer data even though the lock service worked perfectly; fencing tokens reject the stale write |
| 10 | [Leader Election](10-leader-election/) | A crashed leader is replaced in 190 ms; during a partition two nodes believe they lead; identical timeouts deadlock 100 of 100 elections |
| 15 | [Gossip Protocol](15-gossip-protocol/) | 10,000 nodes learn an update in 11 rounds at 2 messages per node per round, even with 30% message loss and 20% of nodes dead |
| 17 | [Merkle Trees](17-merkle-trees/) | 47 hash comparisons find 3 differences among 100,000 keys, and one hashing shortcut lets a forged dataset match the real root |
| 18 | [Raft Consensus](18-raft-consensus/) | In 200 randomized crash-and-partition runs: 0 safety violations with Raft's voting rule, 143 without it |

### Part 5 · Security

| # | Chapter | What the demo proves |
|---|---|---|
| 25 | [Authorization](25-authorization/) | Checking only the login lets one employee read 2,987 other people's documents; random IDs hide them until IDs leak (25 of 25 read); checking every request: 0. Answering 403 reveals 1,987 real IDs, 404 reveals 0 |

### Part 6 · Planning

| # | Chapter | What the demo proves |
|---|---|---|
| 26 | [Capacity Estimation](26-capacity-estimation/) | Rounding every input to one digit changes no estimate by more than 22%; Little's Law predicts 154.2 requests in flight and the simulation measures 154.3; one worker at 95% busy takes 16x its work time, at 50% 2x |

## Ace the interview: classic prompts and the chapters that answer them

Each prompt has a **full 45-minute mock interview** in [`interviews/`](interviews/): clarifying questions, estimates, API, architecture, deep dives that cite the chapter demos, follow-ups, and the red flags interviewers notice.

**Then run the whole design, not just its parts.** [Design 01: URL shortener](designs/01-url-shortener/) imports chapters 01, 02, 03 and 05 and wires them into one service. Its demo sends 100,000 redirects through it (85% never reach the database), adds a cache server mid-traffic (database reads rise 51% with a hash ring and 179% with `hash % N`), and lets a scraper guess 10,000 codes (it finds 0, and the rate limiter lets only 69 reach the database). [Design 02: chat app](designs/02-chat-app/) runs the three traps of a chat app: server clocks 80 ms apart put 11.6% of replies above their question (sequence numbers: 0), retries on a lossy network store 495 duplicates without a `client_message_id` (0 with one), and 100 crash-prone phones still show every message once, in order. [Design 03: payment system](designs/03-payment-system/) charges 2,000 orders through lost replies and crashing workers: 525 orders are charged more than once without idempotency keys, 188 with keys at the API alone, and 0 when the same key goes all the way to the card provider. Calling a provider timeout a failure charges 93 customers for failed orders, and nightly reconciliation finds and refunds every extra charge. [Design 04: news feed](designs/04-news-feed/) runs the same traffic through push, pull and a hybrid: pushing every post to every follower falls 158 s behind because of a few celebrities, pulling reads 25.5 post lists per timeline, and the hybrid has no lag with 10% of push's writes and 49% of pull's reads. All three show 10,000 of 10,000 users the same timeline. [Design 05: a key-value store you can't break](designs/05-kv-store/) puts a hash ring in front of three Raft groups, then attacks it: 50 seeded runs of crashes and partitions, and a linearizability checker that asks whether one plain dict could have given every answer the clients saw. The store passes 50 of 50. Switch on reads from a leader's own copy and 29 runs fail; switch off retry dedupe and 9 fail, each with a proof of at most 3 requests. More designs are coming; see [`designs/`](designs/).

| When the interviewer says... | Read | What you'll be able to discuss |
|---|---|---|
| ["Design a rate limiter"](interviews/01-rate-limiter.md) | 01, 13, 04 | Token bucket vs. sliding window, Redis + Lua atomicity, global limits across regions, 429 + `Retry-After` |
| ["Design TinyURL"](interviews/02-url-shortener.md) | 05, 02, 12, 01, 20, 21, 27 | Base62, collision maths, enumeration attacks, 301 vs. 302, caching the read path, sharding the store, what random codes cost an index, CDN cache keys, stampedes on viral links |
| ["Design a distributed cache"](interviews/03-distributed-cache.md) | 02, 03, 15, 17, 20 | Eviction, consistent hashing with virtual nodes, hot keys, membership by gossip, repairing replicas, stampede defences, write-through vs. write-back |
| ["Design a key-value store"](interviews/04-key-value-store.md) (Dynamo, Cassandra) | 03, 08, 11, 27, 15, 17, 18, 19 | Partitioning, LSM trees against B-trees, Bloom filters on the read path, durability, failure detection, anti-entropy, consensus, stale replica reads |
| ["Design a payment system"](interviews/05-payment-system.md) | 13, 06, 14, 28, 09, 19, 24 | Idempotency keys, at-least-once delivery, an event-sourced ledger, optimistic concurrency, isolation levels, fencing, replication modes for the ledger, tracing a slow checkout |
| ["Design a notification or email service"](interviews/06-notification-service.md) | 06, 13, 07, 01, 23, 24 | Queues and fan-out, dead-letter queues, retries with jitter, breakers on flaky providers, tracing a lost message, late webhooks |
| ["Design nearby drivers"](interviews/07-nearby-drivers.md) (Uber, Yelp) | 16, 12, 02, 23 | Geohash cells and neighbours, sharding by region, caching hot areas, moving objects, late and out-of-order pings |
| ["Design a job scheduler"](interviews/08-job-scheduler.md) | 09, 10, 06, 13 | Leases and fencing so a job runs once, electing the scheduler, queues for the work |
| ["Design a config or coordination service"](interviews/09-coordination-service.md) | 10, 18, 09, 11, 19 | Terms and majorities, log replication, odd cluster sizes, leases built on consensus, why async replication isn't enough |
| ["Design a chat or messaging app"](interviews/10-chat-app.md) | 06, 04, 12, 13, 19, 21, 22 | Per-conversation ordering, connection balancing, sharding by user, duplicate-safe delivery, read-your-writes, media on a CDN, history search |
| ["Design a news feed"](interviews/11-news-feed.md) (Twitter, Instagram) | 06, 02, 12, 03, 20, 21, 26 | Push vs. pull vs. hybrid fan-out, the celebrity problem, timelines as a cache of post IDs, caching only active users, sharding by user, hot post lists, sizing the fan-out workers |

## Test yourself

```bash
python quiz.py        # 10 random questions across all chapters
python quiz.py 03     # every question for one chapter
```

A 112-question multiple-choice quiz (4 per chapter, separate from the 224 interview questions), each with an explanation and the chapter to reread if you miss it. Every chapter also has two hands-on challenges: build the feature, then run `python challenges.py` to check it.

## Night-before cheat sheet

[CHEATSHEET.md](CHEATSHEET.md) puts all 28 chapters on one page: the idea, the trade-off, the number to remember from each demo, and the interview question it answers.

[NUMBERS.md](NUMBERS.md) is the page of figures for estimates: latencies, powers of two, requests per day to per second, and the downtime each nine allows. A test recalculates every computed figure on it.

## What's inside every chapter

1. **The problem**, as a concrete scenario with real-feeling numbers.
2. **How it works**, with a diagram and every term defined before it's used.
3. **The code**: about 150 commented lines, with README links to the exact lines that matter.
4. **A deterministic demo** whose real output is in the README, plus what to notice in it.
5. **Trade-offs**: the approach against its alternatives, and what the chapter deliberately leaves out.
6. **How it's done in production**, with every claim linked to a primary source.
7. **8 interview questions**, each with an answer hint and the likely follow-up.
8. **Red flags**: the mistakes that make interviewers mark you down.
9. **Two hands-on challenges** in `challenges.py`, with tests that pass once you've built them.
10. **Go further**: papers, docs and talks.

## How to study

**Have a month? Follow the [4-week study plan](STUDY_PLAN.md):** one chapter a day, a mock interview every week, checkboxes to tick in your fork, and all 224 interview questions as an [Anki flashcard deck](STUDY_PLAN.md#flashcards).

Shorter routes:

- **Interview in two weeks:** 01, 05, 02, 03, 04, 13, 06, 12. Run each demo, then answer that chapter's interview questions out loud before reading the hints.
- **Fundamentals first:** go in number order. Later chapters import earlier ones (05 uses 02's cache, 12 uses 03's hash, 18 builds on 10's election), so each one builds on what you've already read.
- **Distributed systems deep dive:** 09, 10, 15, 17, 18, after 03 and 11.
- **Data at scale:** 27 and 28 for what happens inside one database, then 19, 20, 21, 22, 23, then 24 to see where a request's time goes.
- **Security:** 05, then 25: why unguessable IDs aren't the same as access control.
- **Before any mock interview:** 26, to size the system in the first five minutes and say why you plan for 70% busy.

The best way to learn any chapter: change one constant in `demo.py`, predict the new output, then run it.

## Contributing

Corrections, new chapters and translations are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first: every chapter follows the same structure, and CI checks that README output matches a real run.

Questions, ideas or something you built on a chapter? Start a thread in [Discussions](https://github.com/mannietech15/system-design-mastery/discussions). Found a wrong number or a broken demo? [Open an issue](https://github.com/mannietech15/system-design-mastery/issues).

## Contributors

<p align="left">
  <a href="https://github.com/mannietech15"><img src="assets/contributors/mannietech15.svg" width="136" alt="Manasseh"></a>
  <a href="https://github.com/Codre01"><img src="assets/contributors/Codre01.svg" width="136" alt="Olaoye Paul Kolade"></a>
  <a href="https://github.com/techkayacodes"><img src="assets/contributors/techkayacodes.svg" width="136" alt="Kemal Codes"></a>
  <a href="https://github.com/ywxy12138"><img src="assets/contributors/ywxy12138.svg" width="136" alt="Ziheng Wang"></a>
  <a href="https://github.com/jamesyshd19-cmyk"><img src="assets/contributors/jamesyshd19-cmyk.svg" width="136" alt="James Yoshida"></a>
  <a href="https://github.com/cloudgpuapp"><img src="assets/contributors/cloudgpuapp.svg" width="136" alt="CloudGPU"></a>
  <a href="https://github.com/iyazici00"><img src="assets/contributors/iyazici00.svg" width="136" alt="isodev"></a>
  <a href="https://github.com/omkar31official-stack"><img src="assets/contributors/omkar31official-stack.svg" width="136" alt="Omkar Thakarkar"></a>
  <a href="https://github.com/MMH5429"><img src="assets/contributors/MMH5429.svg" width="136" alt="MMH5429"></a>
  <a href="https://github.com/Tejaa11"><img src="assets/contributors/Tejaa11.svg" width="136" alt="Tejas Dadhich"></a>
  <a href="https://github.com/rohit51420"><img src="assets/contributors/rohit51420.svg" width="136" alt="Rohit Bhattacharyay"></a>
  <a href="https://github.com/Aadithya-kl"><img src="assets/contributors/Aadithya-kl.svg" width="136" alt="K L Aadithya"></a>
  <a href="https://github.com/Dani-Google"><img src="assets/contributors/Dani-Google.svg" width="136" alt="Danish Dev"></a>
  <a href="https://github.com/Abdulrehman1978"><img src="assets/contributors/Abdulrehman1978.svg" width="136" alt="Abdulrehman Satkut"></a>
  <a href="https://github.com/qorud02"><img src="assets/contributors/qorud02.svg" width="136" alt="Kyunghan Bae"></a>
  <a href="https://github.com/haseemajaz"><img src="assets/contributors/haseemajaz.svg" width="136" alt="Haseem Ajaz"></a>
  <a href="https://github.com/8Ashwinee"><img src="assets/contributors/8Ashwinee.svg" width="136" alt="Ashwinee Siyane"></a>
  <a href="https://github.com/bluzername"><img src="assets/contributors/bluzername.svg" width="136" alt="Evyatar Bluzer"></a>
  <a href="https://github.com/aliang5204"><img src="assets/contributors/aliang5204.svg" width="136" alt="aliang"></a>
  <a href="https://github.com/vzorvaniy"><img src="assets/contributors/vzorvaniy.svg" width="136" alt="vzorvaniy"></a>
  <a href="https://github.com/atom2558"><img src="assets/contributors/atom2558.svg" width="136" alt="atom2558"></a>
  <a href="https://github.com/808kirai"><img src="assets/contributors/808kirai.svg" width="136" alt="Rooney James"></a>
  <a href="https://github.com/zxokam"><img src="assets/contributors/zxokam.svg" width="136" alt="Zaid Coder"></a>
  <a href="https://github.com/princsh"><img src="assets/contributors/princsh.svg" width="136" alt="princsh"></a>
  <a href="https://github.com/Genius-mu"><img src="assets/contributors/Genius-mu.svg" width="136" alt="Mustopha Adegbite"></a>
  <a href="https://github.com/limeefun"><img src="assets/contributors/limeefun.svg" width="136" alt="limeefun"></a>
  <a href="https://github.com/webinstudio-plugins"><img src="assets/contributors/webinstudio-plugins.svg" width="136" alt="Webin Studio"></a>
  <a href="https://github.com/ImagineNotChetng"><img src="assets/contributors/ImagineNotChetng.svg" width="136" alt="Luis A.Muniz Irizarry"></a>
  <a href="https://github.com/laozhej"><img src="assets/contributors/laozhej.svg" width="136" alt="Asahi Arataki"></a>
  <a href="https://github.com/Stephen-Agyemang"><img src="assets/contributors/Stephen-Agyemang.svg" width="136" alt="Stephen Agyemang"></a>
  <a href="https://github.com/inanitynoupcase"><img src="assets/contributors/inanitynoupcase.svg" width="136" alt="BlueDawn"></a>
  <a href="https://github.com/Pioneer113"><img src="assets/contributors/Pioneer113.svg" width="136" alt="Pioneer113"></a>
  <a href="https://github.com/cyber-suraj"><img src="assets/contributors/cyber-suraj.svg" width="136" alt="cyber-suraj"></a>
  <a href="https://github.com/Y-Harsha-Vardhan"><img src="assets/contributors/Y-Harsha-Vardhan.svg" width="136" alt="Nova_Storm07"></a>
  <a href="https://github.com/akshaytheflash"><img src="assets/contributors/akshaytheflash.svg" width="136" alt="Akshay Rajhans"></a>
  <a href="https://github.com/Surgoz"><img src="assets/contributors/Surgoz.svg" width="136" alt="Surgoz"></a>
  <a href="https://github.com/Pybsama"><img src="assets/contributors/Pybsama.svg" width="136" alt="sama Pyb"></a>
  <a href="https://github.com/tolgacodes-dev"><img src="assets/contributors/tolgacodes-dev.svg" width="136" alt="Tolga"></a>
  <a href="https://github.com/Ganeshredd"><img src="assets/contributors/Ganeshredd.svg" width="136" alt="Ganeshredd"></a>
  <a href="https://github.com/santhosh210719"><img src="assets/contributors/santhosh210719.svg" width="136" alt="Santhosh R"></a>
  <a href="https://github.com/lumpenop"><img src="assets/contributors/lumpenop.svg" width="136" alt="LUMPEN"></a>
  <a href="https://github.com/Claniel"><img src="assets/contributors/Claniel.svg" width="136" alt="Claniel"></a>
  <a href="https://github.com/VamikaSinghal"><img src="assets/contributors/VamikaSinghal.svg" width="136" alt="Vamika Singhal"></a>
  <a href="https://github.com/lschiaffino"><img src="assets/contributors/lschiaffino.svg" width="136" alt="Lautaro Schiaffino"></a>
  <a href="https://github.com/Terru03"><img src="assets/contributors/Terru03.svg" width="136" alt="Terru03"></a>
</p>

If this repo helped a concept click, a star helps the next learner find it.

## License

[MIT](LICENSE)
