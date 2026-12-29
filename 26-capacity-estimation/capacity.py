"""Capacity estimation: turn a few assumptions into load and storage, then check the rules.

Every system design interview starts with "how big is this?". Nobody wants exact numbers. They
want the right order of magnitude, quickly, and a design that follows from it. This file does
the arithmetic, then tests the rules of thumb people use with it against simulations.

Reading order:
    1. Assumptions, estimate   - the back-of-the-envelope arithmetic, exact or rounded.
    2. simulate_servers        - requests queueing for N workers, measured from events.
    3. workers_needed          - Little's Law plus headroom: how many workers to provision.

Terms used below:
    QPS          - queries (requests) per second.
    peak factor  - how much busier the busiest time is than the average.
    latency      - the time one request takes, from arrival to answer.
    worker       - anything that handles one request at a time: a thread, a process, a core.
    utilization  - the share of time the workers are busy.
    Little's Law - requests in flight = arrival rate x time each one spends in the system.
"""

from __future__ import annotations

import heapq
import math
import random
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context
from fractions import Fraction

SECONDS_PER_DAY = 86_400
ROUGH_SECONDS_PER_DAY = 100_000  # the interview shortcut: about 10^5, easy to divide by


@dataclass(frozen=True)
class Assumptions:
    writes_per_day: float
    reads_per_write: float
    bytes_per_record: float
    retention_years: float
    peak_factor: float = 2.0  # a common starting guess; measure it once you have real traffic


@dataclass(frozen=True)
class Estimate:
    writes_per_second: float
    reads_per_second: float
    peak_reads_per_second: float
    storage_bytes: float


def round_to_one_digit(value: float) -> float:
    """3,333,333 becomes 3,000,000: the precision you can carry in your head."""
    if value <= 0:
        return value
    # Use the written decimal so a halfway value like 0.15 stays exactly halfway.
    return float(Context(prec=1, rounding=ROUND_HALF_UP).create_decimal(str(value)))


def estimate(assume: Assumptions, rough: bool = False) -> Estimate:
    """The arithmetic. rough=True rounds every input to one digit first, as you would aloud."""
    fields = (assume.writes_per_day, assume.reads_per_write, assume.bytes_per_record,
              assume.retention_years, assume.peak_factor)
    if any(isinstance(v, bool) or not math.isfinite(v) or v <= 0 for v in fields):
        raise ValueError("every assumption must be a finite positive number")
    shape = round_to_one_digit if rough else float
    day = ROUGH_SECONDS_PER_DAY if rough else SECONDS_PER_DAY
    writes, ratio, size, years, peak = map(shape, fields)
    writes_per_second = writes / day
    reads_per_second = writes_per_second * ratio
    days_kept = (400 if rough else 365) * years  # 400: easy to multiply
    return Estimate(writes_per_second, reads_per_second, reads_per_second * peak,
                    writes * days_kept * size)


@dataclass(frozen=True)
class QueueStats:
    arrival_rate: float  # measured requests per second
    average_latency: float  # seconds from arrival to finish, queueing included
    p99_latency: float  # 99% of requests finished at least this fast
    average_in_flight: float  # measured from events, NOT computed with Little's Law
    utilization: float


def simulate_servers(arrival_rate: float, service_time: float, workers: int, requests: int,
                     rng: random.Random) -> QueueStats:
    """Requests arrive at random and wait for the first free worker (first come, first served).

    SIMULATION: arrival gaps and service times are drawn from exponential distributions, the
    textbook model for independent users (an "M/M/c queue"). Real latency has longer tails.
    """
    if (isinstance(arrival_rate, bool) or not math.isfinite(arrival_rate) or arrival_rate <= 0
            or isinstance(service_time, bool) or not math.isfinite(service_time)
            or service_time <= 0
            or not isinstance(workers, int) or isinstance(workers, bool) or workers < 1
            or not isinstance(requests, int) or isinstance(requests, bool) or requests < 2):
        raise ValueError("need finite arrival_rate/service_time > 0, workers >= 1, requests >= 2")
    free_at = [0.0] * workers  # a heap: when each worker next becomes free
    now, latencies, events = 0.0, [], []
    for _ in range(requests):
        now += rng.expovariate(arrival_rate)  # random gaps: requests don't arrive evenly
        work = rng.expovariate(1 / service_time)
        start = max(now, heapq.heappop(free_at))  # wait if every worker is busy
        heapq.heappush(free_at, start + work)
        latencies.append(start + work - now)
        events += [(now, 1), (start + work, -1)]  # one more in flight, later one fewer
    events.sort()
    # Count requests in flight over time, straight from the events, so Little's Law is tested
    # against an independent measurement. Only while traffic is steady: skip the first 10% (the
    # run starts empty, a real server at peak doesn't) and stop at the last arrival (after it
    # the queue only drains). Measured over a whole run, the law would be true by arithmetic.
    window_start = 0.1 * now
    in_flight_area = busy_area = 0.0
    in_flight = 0
    for (time, change), (next_time, _) in zip(events, events[1:]):
        in_flight += change
        span = min(next_time, now) - max(time, window_start)  # the part inside the window
        if span > 0:
            in_flight_area += in_flight * span
            busy_area += min(in_flight, workers) * span  # beyond `workers`, the rest wait
    window = now - window_start
    latencies.sort()
    p99 = latencies[-1 - requests // 100]  # At most 1% of requests can take longer.
    return QueueStats(requests / now, sum(latencies) / requests, p99,
                      in_flight_area / window, busy_area / (workers * window))


def workers_needed(peak_qps: float, seconds_per_request: float,
                   target_utilization: float = 0.7) -> int:
    """Little's Law gives the workers that are busy at peak; dividing by the target utilization
    adds headroom, because queues grow fast as workers approach 100% busy (see the demo)."""
    if peak_qps <= 0 or seconds_per_request <= 0 or not 0 < target_utilization <= 1:
        raise ValueError("need peak_qps > 0, seconds_per_request > 0, 0 < utilization <= 1")
    # Use the written decimal values so a whole-number result cannot round up
    # to an extra worker, while a result genuinely above the boundary still can.
    qps, service_time, utilization = (
        Fraction(str(value)) for value in (peak_qps, seconds_per_request, target_utilization)
    )
    return math.ceil(qps * service_time / utilization)


def human(value: float, unit: str = "") -> str:
    """1_234_567 as '1.2 M', 3e12 bytes as '3.0 TB': the units an interviewer expects."""
    prefixes = ("", "K", "M", "G", "T", "P") if unit == "B" else ("", "K", "M", "B", "T")
    step = 0
    while abs(value) >= 1000 and step < len(prefixes) - 1:
        value, step = value / 1000, step + 1  # K, M, ... are steps of 1,000
    while True:
        number = f"{value:,.0f}" if step == 0 else f"{value:.1f}"
        # A value below 1,000 can round up to 1,000 in the current unit.
        should_promote = abs(float(number.replace(",", ""))) >= 1000
        if not should_promote or step == len(prefixes) - 1:
            break
        value, step = value / 1000, step + 1
    return f"{number} {prefixes[step]}{unit}".rstrip()
