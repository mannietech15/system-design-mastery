"""Demo: the same traffic through push, pull and a hybrid news feed, then check they agree.

SIMULATION: 10,000 users in one process, a follow graph and traffic from seeded generators,
and simulated time (one step is one second). Output is the same on every run.
"""

from __future__ import annotations

import itertools
import random
import statistics

from feed_service import FeedService

USERS = 10_000
FOLLOWS_EACH = 30  # picks per user; repeats collapse, so most follow a few less
POSTS_PER_SECOND = 20
READS_PER_SECOND = 200  # feeds are read far more than they are written
CELEBRITY_SHARE = 0.05  # share of posts written by the 5 most followed users
WORKER_JOBS = 40  # fan-out jobs (chunks of 100 followers) the workers finish per second
CACHED = 2_000  # timelines kept in memory: the most recent readers
PULL_ABOVE = 1_000  # the hybrid pulls authors with more followers than this
SECONDS = 120


def follow_graph(rng: random.Random) -> dict[str, set[str]]:
    """A few users are followed by almost everyone, most by a handful: like real networks."""
    users = [f"u{n}" for n in range(USERS)]
    popularity = list(itertools.accumulate(1 / (rank + 1) for rank in range(USERS)))
    return {user: set(rng.choices(users, cum_weights=popularity, k=FOLLOWS_EACH)) - {user}
            for user in users}


def run(follows: dict[str, set[str]], pull_above: float) -> tuple[FeedService, int, int]:
    now = [0.0]
    feed = FeedService(follows, pull_above, CACHED, clock=lambda: now[0])
    rng = random.Random(7)  # the same posts and reads for every strategy
    users = list(follows)
    celebrities = sorted(users, key=lambda u: len(feed.followers[u]), reverse=True)[:5]
    readers = users[:]
    rng.shuffle(readers)  # how often someone reads has nothing to do with their popularity
    activity = list(itertools.accumulate(1 / (rank + 1) for rank in range(USERS)))
    reads = 0
    for _ in range(SECONDS):
        for _ in range(POSTS_PER_SECOND):
            celebrity = rng.random() < CELEBRITY_SHARE
            feed.post(rng.choice(celebrities) if celebrity else rng.choice(users))
        for reader in rng.choices(readers, cum_weights=activity, k=READS_PER_SECOND):
            feed.read(reader)
            reads += 1
        feed.run_fanout(WORKER_JOBS)
        now[0] += 1
    queued = feed.pending_jobs()
    while feed.run_fanout(WORKER_JOBS):  # traffic stops; the workers finish the backlog
        now[0] += 1
    return feed, reads, queued


def main() -> None:
    print("SIMULATION: 10,000 users in one process; seeded traffic, 1 step = 1 simulated second\n")
    follows = follow_graph(random.Random(42))
    probe = FeedService(follows, float("inf"), 1, clock=lambda: 0.0)
    counts = sorted((len(f) for f in probe.followers.values()), reverse=True)
    top = counts[0]
    print(f"[1/3] Each user follows up to {FOLLOWS_EACH} others, picked by popularity. Followers:")
    print(f"      median user {statistics.median(counts):g}, most followed {top:,}. One post "
          f"from them is {-(-top // probe.chunk)} fan-out jobs of {probe.chunk} followers.")
    print(f"      {SECONDS} s of traffic: {POSTS_PER_SECOND} posts and {READS_PER_SECOND} reads a "
          f"second; workers finish {WORKER_JOBS} jobs a second.\n")

    print("[2/3] The same traffic, three ways. Lag: seconds until every follower has the post.")
    print(f"      {'strategy':<24}{'timeline':>9}{'lists read':>12}{'jobs left':>12}"
          f"{'median lag':>12}{'worst lag':>11}")
    print(f"      {'':<24}{'writes':>9}{'per read':>12}{'at the end':>12}")
    strategies = (("push to everyone", float("inf")), ("pull everything", -1),
                  (f"hybrid: pull > {PULL_ABOVE:,}", PULL_ABOVE))
    feeds = []
    for name, pull_above in strategies:
        feed, reads, queued = run(follows, pull_above)
        feeds.append(feed)
        lags = list(feed.lags.values()) or [0.0]  # pulled posts are seen on the next read
        print(f"      {name:<24}{feed.timeline_writes:>9,}{feed.lists_read / reads:>12.1f}"
              f"{queued:>12,}{statistics.median(lags):>10.0f} s{max(lags):>9.0f} s")
    push, pull, hybrid = feeds
    # Taken now: the agreement check below reads every timeline, which moves these counters.
    worst_push, worst_hybrid = max(push.lags.values()), max(hybrid.lags.values())
    write_share = hybrid.timeline_writes / push.timeline_writes
    read_share = hybrid.lists_read / pull.lists_read
    skipped, missed = push.skipped, 1 - push.cache_hit_rate
    print()

    same = sum(len({tuple(p.id for p in feed.read(user)) for feed in feeds}) == 1
               for user in follows)
    print(f"[3/3] Once the queues drain, all three show the same timeline to {same:,} of "
          f"{USERS:,} users.")
    print(f"      Only {CACHED:,} timelines stay in memory (chapter 02's LRU). Push skipped "
          f"{skipped:,} deliveries")
    print(f"      to users who hadn't read lately, and rebuilt the timeline on the {missed:.0%} "
          f"of reads that missed.\n")
    print(f"RESULT: the worst lag was {worst_push:.0f} s pushing to everyone, {worst_hybrid:.0f} s "
          f"with the hybrid, which made")
    print(f"        {write_share:.0%} of push's timeline writes and {read_share:.0%} of pull's "
          f"list reads.")
    print(f"        All three showed the same timeline to {same:,} of {USERS:,} users.")


if __name__ == "__main__":
    main()
