from __future__ import annotations

import random
import unittest
from collections import Counter

from stream import Event, Result, WindowedCount


def at(event_time: float, arrival_time: float | None = None) -> Event:
    return Event(event_time, event_time if arrival_time is None else arrival_time)


def feed(counter: WindowedCount, *events: Event) -> list[Result]:
    results = []
    for event in events:
        results += counter.process(event)
    return results


class Windows(unittest.TestCase):
    def test_tumbling_window_edges(self) -> None:
        counter = WindowedCount(60)
        results = feed(counter, at(0), at(59.9), at(60), at(125))
        self.assertEqual([(r.window_start, r.total) for r in results], [(0, 2), (60, 1)])

    def test_fractional_window_edges_are_exact(self) -> None:
        # With float `%`, the event at 0.30 landed in the window starting at 0.2.
        counter = WindowedCount(0.1)
        results = feed(counter, at(0.30), at(0.31), at(0.35), at(0.39)) + counter.flush(1.0)
        self.assertEqual([(r.window_start, r.total) for r in results], [(0.3, 4)])
        counter = WindowedCount(0.5)
        results = feed(counter, at(1.0), at(1.49), at(1.5)) + counter.flush(9.0)
        self.assertEqual([(r.window_start, r.total) for r in results], [(1.0, 2), (1.5, 1)])

    def test_fractional_window_fires_when_the_watermark_reaches_its_end(self) -> None:
        # In floats 0.2 + 0.1 is 0.30000000000000004, so window [0.2, 0.3) did not fire at 0.3.
        counter = WindowedCount(0.1)
        self.assertEqual(feed(counter, at(0.2)), [])
        self.assertEqual(feed(counter, at(0.3)), [Result(0.2, 1, 0.3, update=False)])

    def test_rejects_bad_configuration(self) -> None:
        nan, inf = float("nan"), float("inf")
        for bad in ({"size": 0}, {"size": 60, "max_delay": -1},
                    {"size": 60, "allowed_lateness": -1},
                    {"size": nan}, {"size": inf}, {"size": True},
                    {"size": 60, "max_delay": nan}, {"size": 60, "max_delay": inf},
                    {"size": 60, "max_delay": True},
                    {"size": 60, "allowed_lateness": nan}, {"size": 60, "allowed_lateness": inf},
                    {"size": 60, "allowed_lateness": True}):
            with self.subTest(**bad), self.assertRaises(ValueError):
                WindowedCount(**bad)  # type: ignore[arg-type]

    def test_flush_fires_every_open_window(self) -> None:
        counter = WindowedCount(60, max_delay=1000)
        self.assertEqual(feed(counter, at(10), at(70)), [])
        self.assertEqual([r.window_start for r in counter.flush(now=80)], [0, 60])
        self.assertEqual(counter.totals, {})  # state freed


class Watermarks(unittest.TestCase):
    def test_window_waits_for_the_watermark(self) -> None:
        counter = WindowedCount(60, max_delay=5)
        self.assertEqual(feed(counter, at(30), at(64)), [])  # watermark 59: not yet
        self.assertEqual([r.total for r in feed(counter, at(65))], [1])  # watermark 60

    def test_fractional_max_delay_publishes_at_the_window_end(self) -> None:
        counter = WindowedCount(0.1, max_delay=0.1)
        self.assertEqual(feed(counter, at(0.1), at(0.29)), [])
        self.assertEqual(feed(counter, at(0.3)), [Result(0.1, 1, 0.3, update=False)])
        self.assertEqual(counter.watermark, 0.2)
        self.assertEqual(feed(counter, at(0.15, arrival_time=0.31)), [])
        self.assertEqual(counter.watermark, 0.2)
        self.assertEqual(counter.dropped, 1)

    def test_out_of_order_within_max_delay_is_counted_in_the_first_result(self) -> None:
        counter = WindowedCount(60, max_delay=10)
        results = feed(counter, at(58), at(62), at(55, arrival_time=63), at(71))
        self.assertEqual(results[0].total, 2)
        self.assertFalse(results[0].update)

    def test_rejects_far_future_timestamps_without_moving_watermark(self) -> None:
        counter = WindowedCount(60, max_ahead=5)
        feed(counter, at(10), at(4_000_000_000, 25), at(34, 30))
        self.assertEqual((counter.watermark, counter.rejected), (34, 1))
        feed(counter, *(at(t) for t in range(35, 330)))
        self.assertEqual(counter.dropped, 0)
        with self.assertRaises(ValueError):
            WindowedCount(60, max_ahead=float("nan"))

    def test_watermark_never_goes_backwards(self) -> None:
        counter = WindowedCount(60, max_delay=5)
        feed(counter, at(100), at(20, arrival_time=101))
        self.assertEqual(counter.watermark, 95)


class Lateness(unittest.TestCase):
    def test_late_event_within_lateness_publishes_a_correction(self) -> None:
        counter = WindowedCount(60, allowed_lateness=120)
        feed(counter, at(10), at(70))  # window 0 fires with 1
        results = feed(counter, at(20, arrival_time=90))
        self.assertEqual(results, [Result(0, 2, 90, update=True)])

    def test_too_late_event_is_dropped_and_state_is_freed(self) -> None:
        counter = WindowedCount(60, allowed_lateness=30)
        feed(counter, at(10), at(95))  # watermark 95 >= 60 + 30: window 0 freed
        self.assertNotIn(0, counter.totals)
        self.assertEqual(feed(counter, at(5, arrival_time=96)), [])
        self.assertEqual(counter.dropped, 1)

    def test_fractional_lateness_frees_state_when_the_watermark_reaches_it(self) -> None:
        # In floats 0.2 + 0.1 + 0.3 is 0.6000000000000001, so window 0.2 outlived its lateness.
        counter = WindowedCount(0.1, allowed_lateness=0.3)
        feed(counter, at(0.2), at(0.6))
        self.assertNotIn(0.2, counter.totals)
        self.assertEqual(feed(counter, at(0.25, arrival_time=0.61)), [])
        self.assertEqual(counter.dropped, 1)

    def test_no_lateness_means_late_events_are_dropped(self) -> None:
        counter = WindowedCount(60)
        feed(counter, at(10), at(61), at(30, arrival_time=62))
        self.assertEqual(counter.dropped, 1)


class ProcessingTime(unittest.TestCase):
    def test_delayed_event_lands_in_its_arrival_minute(self) -> None:
        counter = WindowedCount(60, use_event_time=False)
        results = feed(counter, at(50, arrival_time=50), at(55, arrival_time=70))
        results += counter.flush(now=200)  # the tap from second 55 counts in minute 1
        self.assertEqual([(r.window_start, r.total) for r in results], [(0, 1), (60, 1)])


class Property(unittest.TestCase):
    def test_enough_lateness_makes_every_final_count_exact(self) -> None:
        rng = random.Random(7)
        events = [Event(t, t + rng.choice([rng.uniform(0, 2), rng.uniform(100, 400)]))
                  for t in (rng.uniform(0, 1000) for _ in range(3000))]
        events.sort(key=lambda e: e.arrival_time)
        truth = Counter(e.event_time // 60 * 60 for e in events)
        counter = WindowedCount(60, max_delay=2, allowed_lateness=400)
        results = feed(counter, *events) + counter.flush(events[-1].arrival_time)
        final = {r.window_start: r.total for r in results}  # last result per window
        self.assertEqual(counter.dropped, 0)
        self.assertEqual(final, dict(truth))


if __name__ == "__main__":
    unittest.main()
