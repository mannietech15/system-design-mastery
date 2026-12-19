"""Stream processing: counting events per minute when events arrive late and out of order.

A *stream* never ends, so you can't wait for "all the data" before computing a result. Instead
you cut it into *windows* (here: one per minute) and emit each window's result at some point.
The hard part is deciding WHEN. A phone that was offline in a tunnel uploads its taps ten
minutes late: do they count toward the minute they happened in, or the minute they arrived?
And how long do you wait for stragglers before publishing the count?

Reading order:
    1. Event / Result        - what flows in and what comes out.
    2. WindowedCount.process - put an event in its window, move the watermark, fire windows.
    3. WindowedCount._fire   - emit windows the watermark has passed; free expired state.

Terms used below:
    event time       - when the event happened, stamped by the device.
    processing time  - when the event reached us. Always later, sometimes by minutes.
    tumbling window  - fixed, non-overlapping intervals: [0, 60), [60, 120), ...
    watermark        - the system's claim "I've probably seen every event older than this".
                       Here: newest event time seen minus a fixed max_delay.
    allowed lateness - how long after the watermark passes a window we still accept late
                       events for it, emitting a corrected result each time.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True)
class Event:
    event_time: float  # seconds: when it happened on the device
    arrival_time: float  # seconds: when it reached the stream processor
    value: int = 1


@dataclass(frozen=True)
class Result:
    window_start: float
    total: int
    emitted_at: float  # processing time when this result was published
    update: bool  # True: a correction to a result already published for this window


class WindowedCount:
    def __init__(self, size: float, max_delay: float = 0.0, allowed_lateness: float = 0.0,
                 use_event_time: bool = True, max_ahead: float | None = None) -> None:
        # bool subclasses int, and NaN fails every comparison, so check both explicitly.
        if isinstance(size, bool) or not math.isfinite(size) or size <= 0:
            raise ValueError(f"window size must be a finite number > 0, got {size!r}")
        for name, value in (("max_delay", max_delay), ("allowed_lateness", allowed_lateness)):
            if isinstance(value, bool) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be a finite number >= 0, got {value!r}")
        if max_ahead is not None and (
            isinstance(max_ahead, bool) or not math.isfinite(max_ahead) or max_ahead < 0
        ):
            raise ValueError("max_ahead must be finite and >= 0")
        self.max_ahead = max_ahead
        self.rejected = 0  # timestamps too far ahead of the arrival clock
        self.size = size
        # Float `%` is exact for a whole-number size, and fast. A fractional size needs exact
        # arithmetic on the written decimals: in floats 0.3 % 0.1 is 0.0999..., which put an
        # event at 0.3 in the window starting at 0.2.
        self._exact_size = None if float(size).is_integer() else Fraction(str(size))
        self.max_delay = max_delay
        self.allowed_lateness = allowed_lateness
        self.use_event_time = use_event_time
        self.watermark = -math.inf
        self.totals: dict[float, int] = {}  # window start -> running total, while kept
        self.fired: set[float] = set()  # windows whose first result is already out
        self.dropped = 0  # events that arrived after their window's state was freed
        self.peak_windows = 0  # most windows held in memory at once

    def process(self, event: Event) -> list[Result]:
        if self.max_ahead is not None and event.event_time > event.arrival_time + self.max_ahead:
            self.rejected += 1  # a bad device clock must not advance the watermark
            return []
        now = event.arrival_time
        time = event.event_time if self.use_event_time else now
        if self._exact_size is None:
            start = time - time % self.size
        else:
            exact = math.floor(Fraction(str(time)) / self._exact_size) * self._exact_size
            start = float(exact)
        results = []
        if self._end(start, self.allowed_lateness) <= self.watermark:
            # Too late: we promised this window was finished and threw its state away.
            self.dropped += 1
        else:
            self.totals[start] = self.totals.get(start, 0) + event.value
            if start in self.fired:  # late but allowed: publish the corrected total now
                results.append(Result(start, self.totals[start], now, update=True))
        # The watermark trails the newest event time by max_delay, and never goes backwards.
        if not self.max_delay or (float(time).is_integer() and float(self.max_delay).is_integer()):
            candidate = time - self.max_delay
        else:
            # Use the same decimal arithmetic as window ends so 0.3 - 0.1 reaches 0.2.
            candidate = float(Fraction(str(time)) - Fraction(str(self.max_delay)))
        self.watermark = max(self.watermark, candidate)
        results += self._fire(now)
        self.peak_windows = max(self.peak_windows, len(self.totals))
        return results

    def flush(self, now: float) -> list[Result]:
        """End of input: every open window is complete. Real streams rarely end."""
        self.watermark = math.inf
        return self._fire(now)

    def _fire(self, now: float) -> list[Result]:
        results = []
        for start in sorted(self.totals):
            if self._end(start) <= self.watermark and start not in self.fired:
                self.fired.add(start)  # first result: as complete as the watermark promises
                results.append(Result(start, self.totals[start], now, update=False))
            if self._end(start, self.allowed_lateness) <= self.watermark:
                # Past allowed lateness: free the state. Without this, memory grows forever.
                del self.totals[start]
                self.fired.discard(start)
        return results

    def _end(self, start: float, extra: float = 0.0) -> float:
        """start + size + extra: when a window ends, or stops taking late events."""
        if self._exact_size is None and float(extra).is_integer():
            return start + self.size + extra  # whole numbers: float addition is exact
        # In floats 0.2 + 0.1 is 0.30000000000000004, so window [0.2, 0.3) would not fire when
        # the watermark reached 0.3. Add the written decimals exactly instead.
        return float(Fraction(str(start)) + Fraction(str(self.size)) + Fraction(str(extra)))
