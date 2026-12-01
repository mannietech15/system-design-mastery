![system-design-mastery](assets/banner.svg)

System design concepts implemented as small, tested Python modules you can read in one sitting and run with one command. Each chapter is about 150 lines of standard-library Python 3.11+, with nothing to install.

It's written for developers learning system design, preparing for interviews, or wanting a reference implementation to point a colleague at.

## How to use this repo

```bash
git clone https://github.com/mannietech15/system-design-mastery.git
cd system-design-mastery/01-rate-limiter
python demo.py
python -m unittest
```

Each chapter folder has the same four files: `README.md` (the lesson), the implementation, `demo.py`, and the tests.

## Chapters

| # | Chapter | Concepts | Status |
|---|---|---|---|
| 01 | [Rate Limiter](01-rate-limiter/) | token bucket, sliding window | In review |
| 02 | LRU Cache | eviction, O(1) design | Planned |
| 03 | Consistent Hashing | hash ring, virtual nodes | Planned |
| 04 | Load Balancer | round robin, health checks | Planned |
| 05 | URL Shortener | base62, caching | Planned |
| 06 | Message Queue | pub/sub, delivery guarantees | Planned |
| 07 | Circuit Breaker | failure detection, half-open state | Planned |
| 08 | Bloom Filter | bit array, false positives | Planned |
| 09 | Distributed Lock | leases, fencing tokens | Planned |
| 10 | Leader Election | heartbeats, term numbers | Planned |
| 11 | Write-Ahead Log | append-only log, crash recovery | Planned |
| 12 | Database Sharding | range vs. hash partitioning | Planned |
| 13 | Idempotency Keys & Retries | deduplication, exponential backoff | Planned |
| 14 | Event Sourcing | event store, state projection | Planned |
| 15 | Gossip Protocol | epidemic broadcast, convergence | Planned |
| 16 | Geohashing | spatial indexing, proximity search | Planned |
| 17 | Merkle Trees | hash trees, anti-entropy sync | Planned |
| 18 | Raft Consensus | leader election, log replication | Planned |

## Contributing

Corrections, new chapters and translations are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first.

## Contributors

- [mannietech15](https://github.com/mannietech15): author and maintainer
- [Claude Code](https://claude.com/claude-code) (Anthropic): AI pair programmer on the chapters, tests and tooling

## License

[MIT](LICENSE)
