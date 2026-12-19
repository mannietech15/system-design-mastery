from __future__ import annotations

import random
import unittest

from feed_service import FeedService

INF = float("inf")


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def star(fans: int) -> dict[str, set[str]]:
    """One celebrity followed by `fans` users, plus "pal", whom only fan0 follows."""
    follows = {f"fan{n}": {"celeb"} for n in range(fans)}
    follows["fan0"].add("pal")
    return {"celeb": set(), "pal": set(), **follows}


def drain(feed: FeedService) -> None:
    while feed.run_fanout(1_000):
        pass


class StrategyTest(unittest.TestCase):
    def test_push_copies_a_post_into_each_active_followers_timeline(self) -> None:
        feed = FeedService(star(5), INF, cached_timelines=10, clock=Clock())
        for n in range(5):
            feed.read(f"fan{n}")  # active: each now has a cached timeline
        reads_before = feed.lists_read
        post = feed.post("celeb")
        drain(feed)
        self.assertEqual(feed.pending_jobs(), 0)  # every job was acked
        self.assertEqual(feed.timeline_writes, 5)
        self.assertEqual(feed.read("fan3"), [post])
        self.assertEqual(feed.lists_read, reads_before)  # served from the cache: no queries

    def test_pull_writes_nothing_and_reads_every_followed_author(self) -> None:
        feed = FeedService(star(5), -1, cached_timelines=10, clock=Clock())
        post = feed.post("celeb")
        self.assertEqual(feed.pending_jobs(), 0)
        self.assertEqual(feed.read("fan0"), [post])
        self.assertEqual(feed.lists_read, 2)  # celeb and pal
        self.assertEqual(feed.timeline_writes, 0)

    def test_the_hybrid_pulls_only_authors_above_the_threshold(self) -> None:
        feed = FeedService(star(5), pull_above=3, cached_timelines=10, clock=Clock())
        feed.post("celeb")  # 5 followers: pulled
        self.assertEqual(feed.pending_jobs(), 0)
        feed.post("pal")  # 1 follower: pushed
        self.assertEqual(feed.pending_jobs(), 1)
        at_threshold = FeedService(star(5), pull_above=5, cached_timelines=10, clock=Clock())
        at_threshold.post("celeb")  # exactly 5 followers is not MORE than 5: pushed
        self.assertEqual(at_threshold.pending_jobs(), 1)

    def test_a_timeline_is_newest_first_and_bounded(self) -> None:
        feed = FeedService(star(2), INF, cached_timelines=10, clock=Clock(), timeline_length=3)
        feed.read("fan1")
        posts = [feed.post("celeb") for _ in range(5)]
        drain(feed)
        self.assertEqual(feed.read("fan1"), posts[:-4:-1])
        # Memory is the point of the bound, so check the stored timeline, not just the answer.
        self.assertEqual(len(feed._lists["fan1"]), 3)


class AgreementTest(unittest.TestCase):
    def test_every_strategy_shows_every_user_the_same_timeline(self) -> None:
        # The property the design rests on: push, pull and hybrids are different ways to
        # build the SAME timeline. A small cache forces evictions and rebuilds along the way.
        rng = random.Random(1)
        users = [f"u{n}" for n in range(60)]
        follows = {u: set(rng.choices(users, weights=range(60, 0, -1), k=8)) - {u}
                   for u in users}
        script = [(rng.random() < 0.3, rng.choice(users)) for _ in range(1_500)]
        timelines = []
        for pull_above in (INF, -1, 5, 20):
            feed = FeedService(follows, pull_above, cached_timelines=10, clock=Clock(),
                               timeline_length=8, chunk=4)
            for is_post, user in script:
                if is_post:
                    feed.post(user)
                else:
                    feed.read(user)
                feed.run_fanout(2)  # workers fall behind, then catch up below
            drain(feed)
            timelines.append({u: [p.id for p in feed.read(u)] for u in users})
        for other in timelines[1:]:
            self.assertEqual(other, timelines[0])
        self.assertTrue(any(timelines[0].values()))  # and they aren't all empty


class CacheTest(unittest.TestCase):
    def test_inactive_users_are_skipped_and_rebuilt_without_losing_a_post(self) -> None:
        feed = FeedService(star(3), INF, cached_timelines=1, clock=Clock())
        feed.read("fan1")
        feed.read("fan2")  # evicts fan1: only one timeline fits
        post = feed.post("celeb")
        drain(feed)
        self.assertEqual((feed.timeline_writes, feed.skipped), (1, 2))  # fan2 only
        self.assertEqual(feed.read("fan1"), [post])  # rebuilt from the post lists

    def test_a_delivery_does_not_count_as_a_visit(self) -> None:
        # Fan-out must not touch the LRU order or its hit counts: a celebrity's followers
        # would otherwise look active forever, and the least recent reader would be wrong.
        feed = FeedService(star(2), INF, cached_timelines=10, clock=Clock())
        feed.read("fan0")
        feed.read("fan1")  # two misses: both timelines are new
        feed.post("celeb")
        drain(feed)
        self.assertEqual(feed.cache_hit_rate, 0.0)

    def test_a_rebuild_before_delivery_does_not_duplicate_the_post(self) -> None:
        feed = FeedService(star(2), INF, cached_timelines=10, clock=Clock())
        post = feed.post("celeb")
        self.assertEqual(feed.read("fan1"), [post])  # rebuilt while the job still waits
        drain(feed)
        self.assertEqual(feed.read("fan1"), [post])
        self.assertEqual(feed.timeline_writes, 0)


class LagTest(unittest.TestCase):
    def test_a_big_fan_out_takes_one_job_per_chunk(self) -> None:
        clock = Clock()
        feed = FeedService(star(25), INF, cached_timelines=30, clock=clock, chunk=10)
        post = feed.post("celeb")
        self.assertEqual(feed.pending_jobs(), 3)  # 25 followers in chunks of 10
        for _ in range(3):
            self.assertNotIn(post.id, feed.lags)  # not every follower has it yet
            feed.run_fanout(1)  # one job a second
            clock.now += 1
        self.assertEqual(feed.lags[post.id], 2)

    def test_an_ordinary_post_waits_behind_a_celebrity_fan_out(self) -> None:
        clock = Clock()
        feed = FeedService(star(25), INF, cached_timelines=30, clock=clock, chunk=10)
        feed.post("celeb")
        ordinary = feed.post("pal")  # one follower, but queued behind 3 celebrity jobs
        while feed.run_fanout(1):
            clock.now += 1
        self.assertEqual(feed.lags[ordinary.id], 3)


class SettingsTest(unittest.TestCase):
    def test_feed_sizes_must_be_positive_integers(self) -> None:
        for name in ("timeline_length", "chunk"):
            for value in (0, -1, 2.5, 1.0, True, False):
                with self.subTest(name=name, value=value):
                    with self.assertRaises(ValueError) as error:
                        FeedService(star(1), INF, 10, Clock(), **{name: value})
                    self.assertIn(name, str(error.exception))
                    self.assertIn(repr(value), str(error.exception))

    def test_minimum_feed_sizes_are_valid(self) -> None:
        feed = FeedService(star(1), INF, 10, Clock(), timeline_length=1, chunk=1)
        feed.read("fan0")
        feed.post("celeb")
        newest = feed.post("celeb")
        drain(feed)
        self.assertEqual(feed.read("fan0"), [newest])

    def test_zero_cache_capacity_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            FeedService(star(1), INF, 0, Clock())  # chapter 02's cache needs capacity >= 1

    def test_following_an_unknown_user_is_an_error(self) -> None:
        with self.assertRaises(KeyError):
            FeedService({"a": {"ghost"}}, INF, 10, Clock())


if __name__ == "__main__":
    unittest.main()
