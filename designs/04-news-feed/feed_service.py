"""Design a news feed, end to end: fan-out on write, fan-out on read, and the hybrid.

SIMULATION: the servers are one object, the network is method calls, and time is a number the
caller moves forward. What's real is the logic, and two chapters are imported unchanged:

    post:   append to the author's post list, the source of truth. Then, unless the author has
            more than `pull_above` followers, one fan-out job per chunk of followers goes on a
            queue (chapter 06).
    fanout: workers take jobs, oldest first, and copy the post into each follower's timeline.
    read:   the user's cached timeline (chapter 02's LRU: only recently active users keep one;
            anyone else's is rebuilt), merged with the newest posts of every followed author
            who is pulled.

Terms used below:
    timeline     - the newest posts from the people a user follows: what the app shows.
    fan-out on write ("push") - copy each post into every follower's timeline as it's posted.
    fan-out on read ("pull")  - build the timeline when it's read, from each author's posts.
    pull_above   - authors with more followers than this are pulled, everyone else is pushed.
                   infinity is pure push, -1 is pure pull, and anything between is a hybrid.
    lag          - seconds from posting until the post is in every follower's timeline.
"""

from __future__ import annotations

import itertools
import math
import sys
from bisect import insort
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

# Import the chapters, never copy them. Their folders aren't packages (names start with
# digits), so each one goes on the import path. parents[2] is the repo root.
REPO = Path(__file__).resolve().parents[2]
for chapter in ("02-lru-cache", "06-message-queue"):
    sys.path.insert(0, str(REPO / chapter))
from lru_cache import LRUCache  # noqa: E402
from message_queue import Queue  # noqa: E402

Clock = Callable[[], float]


@dataclass(frozen=True)
class Post:
    id: int  # set in ONE place, in posting order, so a bigger id is always a newer post
    author: str
    posted_at: float


class FeedService:
    def __init__(self, follows: dict[str, set[str]], pull_above: float, cached_timelines: int,
                 clock: Clock, timeline_length: int = 50, chunk: int = 100) -> None:
        # Infinity pushes everything; -1 pulls everything. NaN silently pushes everything.
        if isinstance(pull_above, bool) or (
            isinstance(pull_above, float) and math.isnan(pull_above)
        ):
            raise ValueError("pull_above must not be NaN or a boolean")
        if timeline_length < 1 or chunk < 1:
            raise ValueError("timeline_length and chunk must be >= 1")
        self.following = {user: sorted(authors) for user, authors in follows.items()}
        self.followers: dict[str, list[str]] = {user: [] for user in follows}
        for user, authors in self.following.items():
            for author in authors:
                self.followers[author].append(user)  # a KeyError means an unknown author
        self.pull_above = pull_above
        self.timeline_length = timeline_length
        self.chunk = chunk
        self._clock = clock
        self._posts: dict[str, list[Post]] = {user: [] for user in follows}  # the truth
        self._by_id: dict[int, Post] = {}
        self._ids = itertools.count(1)
        self._cache: LRUCache[str, list[int]] = LRUCache(cached_timelines)
        # The same list objects as the cache holds, so fan-out can write into a timeline
        # without calling cache.get, which would count a delivery as the user visiting.
        self._lists: dict[str, list[int]] = {}
        self._jobs = Queue("fanout", visibility_timeout=30.0, clock=clock)
        self._chunks_left: dict[int, int] = {}
        self.timeline_writes = 0  # post ids copied into timelines: the write cost
        self.lists_read = 0  # authors' post lists read while building timelines: the read cost
        self.skipped = 0  # deliveries skipped because the follower has no cached timeline
        self.lags: dict[int, float] = {}  # post id -> lag, for pushed posts once delivered

    def pulled(self, author: str) -> bool:
        return len(self.followers[author]) > self.pull_above

    def post(self, author: str) -> Post:
        post = Post(next(self._ids), author, self._clock())
        self._posts[author].append(post)
        self._by_id[post.id] = post
        if self.pulled(author) or not self.followers[author]:
            return post  # readers fetch it themselves, when they read
        starts = range(0, len(self.followers[author]), self.chunk)
        self._chunks_left[post.id] = len(starts)
        for start in starts:  # chunks, so many workers can share one big fan-out
            self._jobs.send(f"{post.id} {start}")
        return post

    def run_fanout(self, jobs: int) -> int:
        """Workers handle up to `jobs` chunks, oldest first. Returns how many they handled."""
        done = 0
        while done < jobs and (job := self._jobs.receive()) is not None:
            post_id, start = map(int, job.body.split())
            post = self._by_id[post_id]
            for follower in self.followers[post.author][start:start + self.chunk]:
                timeline = self._lists.get(follower)
                if timeline is None:
                    # Not active lately, so no cached timeline: skip the write. If they come
                    # back, their timeline is rebuilt from the post lists, which have this post.
                    self.skipped += 1
                elif post_id not in timeline:  # a rebuild or a retried job may have added it
                    insort(timeline, post_id)
                    del timeline[:-self.timeline_length]  # keep only the newest
                    self.timeline_writes += 1
            self._jobs.delete(job.receipt)  # only after the writes: a crash means a retry
            self._chunks_left[post_id] -= 1
            if self._chunks_left[post_id] == 0:
                self.lags[post_id] = self._clock() - post.posted_at
            done += 1
        return done

    def pending_jobs(self) -> int:
        return len(self._jobs)

    def read(self, user: str) -> list[Post]:
        """The user's timeline, newest first."""
        timeline = self._cache.get(user)
        if timeline is None:  # not active lately: rebuild what fan-out would have written
            timeline = self._newest(a for a in self.following[user] if not self.pulled(a))
            evicted = self._cache.put(user, timeline)
            self._lists[user] = timeline
            if evicted is not None:
                del self._lists[evicted[0]]  # stop fanning out to the least recent reader
        pulled = self._newest(a for a in self.following[user] if self.pulled(a))
        merged = sorted(set(timeline) | set(pulled))[-self.timeline_length:]
        return [self._by_id[post_id] for post_id in reversed(merged)]

    def _newest(self, authors: Iterable[str]) -> list[int]:
        newest: list[int] = []
        for author in authors:
            self.lists_read += 1  # one query per author: pulling many authors is slow
            newest += [post.id for post in self._posts[author][-self.timeline_length:]]
        return sorted(newest)[-self.timeline_length:]

    @property
    def cache_hit_rate(self) -> float:
        return self._cache.hit_rate
