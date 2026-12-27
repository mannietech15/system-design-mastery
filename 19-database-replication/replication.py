"""Leader-follower replication: copies for reads and failover, and what each copy costs.

A *primary* (leader) takes every write and streams them, in order, to *replicas* (followers).
Replicas serve reads and stand by to take over if the primary dies. The hard questions are all
about timing: when do you tell the client "saved"? How stale can a replica read be? Which
acknowledged writes disappear when the primary crashes?

Reading order:
    1. Replica             - receives entries in order, after a network delay.
    2. ReplicatedDatabase  - writes in three modes, reads with an optional freshness token,
                             and failover that counts the acknowledged writes it loses.

Terms used below:
    LSN            - log sequence number: the position of a write in the primary's log (1, 2...).
    replication lag - how far behind the primary a replica is.
    async          - acknowledge the client immediately; replicas catch up later.
    semi-sync      - acknowledge once at least ONE replica has received the write.
    sync           - acknowledge once EVERY replica has received the write.
    read-your-writes - a client always sees its own latest write, even when reading a replica.
"""

from __future__ import annotations

import bisect
import math
import random
from dataclasses import dataclass, field

MODES = ("async", "semi-sync", "sync")


@dataclass
class Replica:
    name: str
    delay_ms: tuple[float, float]  # each entry takes a random time in this range to arrive
    arrivals: list[float] = field(default_factory=list)  # arrival time of entry LSN = index+1

    def __post_init__(self) -> None:
        pair = self.delay_ms
        if (not isinstance(pair, (tuple, list)) or len(pair) != 2
                or any(isinstance(x, bool) or not isinstance(x, (int, float))
                       or not math.isfinite(x) for x in pair)
                or not 0 <= pair[0] <= pair[1]):
            raise ValueError(f"delay_ms must be two numbers with 0 <= low <= high, got {pair!r}")

    def lsn_at(self, time_ms: float) -> int:
        """How many entries this replica has received by `time_ms`."""
        # Entries arrive in log order (each waits for the one before), so arrivals are sorted.
        return bisect.bisect_right(self.arrivals, time_ms)


class ReplicatedDatabase:
    def __init__(self, replicas: list[Replica], mode: str, rng: random.Random) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
        if not replicas:
            raise ValueError("need at least one replica")
        self.replicas = replicas
        self.mode = mode
        self._rng = rng
        self.log: list[tuple[str, str]] = []  # (key, value); LSN n is log[n - 1]
        self.acked_at: list[float] = []  # when the client was told "saved", per LSN
        self.written_at: list[float] = []

    def write(self, key: str, value: str, now_ms: float) -> tuple[int, float]:
        """Append a write at `now_ms`. Returns (LSN, the time the client gets its ack)."""
        self.log.append((key, value))
        self.written_at.append(now_ms)
        arrivals = []
        for replica in self.replicas:
            sent = now_ms + self._rng.uniform(*replica.delay_ms)
            # In order: an entry can't be received before the one ahead of it.
            arrived = max(sent, replica.arrivals[-1]) if replica.arrivals else sent
            replica.arrivals.append(arrived)
            arrivals.append(arrived)
        if self.mode == "async":
            acked = now_ms  # don't wait for anyone
        elif self.mode == "semi-sync":
            acked = min(arrivals)  # the first replica to have it
        else:
            acked = max(arrivals)  # every replica has it
        self.acked_at.append(acked)
        return len(self.log), acked

    def read(self, key: str, replica: Replica, now_ms: float,
             min_lsn: int = 0) -> tuple[str | None, str]:
        """Read `key` from `replica` as of now. With min_lsn (a read-your-writes token), a
        replica that hasn't caught up to it can't answer, so the read goes to the primary."""
        upto = replica.lsn_at(now_ms)
        source = replica.name
        if upto < min_lsn:
            # Too stale for this client: ask the primary. It has every write made by now, but not
            # the ones the simulation has already queued up for later.
            upto, source = bisect.bisect_right(self.written_at, now_ms), "primary"
        value = None
        for entry_key, entry_value in self.log[:upto]:
            if entry_key == key:
                value = entry_value
        return value, source

    def fail_over(self, crash_ms: float,
                  survivors: list[Replica] | None = None) -> tuple[Replica, list[int]]:
        """The primary dies at crash_ms. Promote the most up-to-date surviving replica.

        Returns (the new primary, LSNs that clients were told were saved but are now gone).
        `survivors` models replicas lost in the same incident (default: all survived).
        """
        candidates = survivors if survivors is not None else self.replicas
        if not candidates:
            raise ValueError("no replica survived to promote")
        best = max(candidates, key=lambda r: r.lsn_at(crash_ms))
        kept = best.lsn_at(crash_ms)
        lost = [lsn for lsn in range(kept + 1, len(self.log) + 1)
                if self.written_at[lsn - 1] <= crash_ms and self.acked_at[lsn - 1] <= crash_ms]
        return best, lost
