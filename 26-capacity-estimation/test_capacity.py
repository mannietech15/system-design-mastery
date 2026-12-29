from __future__ import annotations

import random
import unittest
from unittest.mock import Mock

from capacity import (Assumptions, estimate, human, round_to_one_digit, simulate_servers,
                      workers_needed)

SHORTENER = Assumptions(writes_per_day=100e6 / 30, reads_per_write=100, bytes_per_record=500,
                        retention_years=5)


class EstimateTest(unittest.TestCase):
    def test_the_arithmetic_matches_a_hand_calculation(self) -> None:
        result = estimate(SHORTENER)
        self.assertAlmostEqual(result.writes_per_second, 100e6 / 30 / 86_400)
        self.assertAlmostEqual(result.reads_per_second, result.writes_per_second * 100)
        self.assertAlmostEqual(result.peak_reads_per_second, result.reads_per_second * 2)
        self.assertAlmostEqual(result.storage_bytes, 100e6 / 30 * 365 * 5 * 500)

    def test_the_rough_estimate_uses_the_shortcuts(self) -> None:
        rough = estimate(SHORTENER, rough=True)
        self.assertEqual(rough.writes_per_second, 3_000_000 / 100_000)  # a day is 10^5 s
        self.assertEqual(rough.storage_bytes, 3_000_000 * 400 * 5 * 500)  # a year is 400 days

    def test_the_peak_factor_scales_the_peak(self) -> None:
        busy_evenings = Assumptions(1e6, 10, 100, 1, peak_factor=3.5)
        result = estimate(busy_evenings)
        self.assertAlmostEqual(result.peak_reads_per_second, result.reads_per_second * 3.5)

    def test_rounding_keeps_one_digit(self) -> None:
        self.assertEqual(round_to_one_digit(3_333_333), 3_000_000)
        self.assertEqual(round_to_one_digit(86_400), 90_000)
        self.assertEqual(round_to_one_digit(0.042), 0.04)
        self.assertEqual(round_to_one_digit(7), 7)

    def test_halves_round_up(self) -> None:
        for value in range(1_500, 9_000, 1_000):
            with self.subTest(value=value):
                self.assertEqual(round_to_one_digit(value), value + 500)
        self.assertEqual(round_to_one_digit(0.15), 0.2)
        self.assertEqual(round_to_one_digit(0.149), 0.1)

    def test_rough_estimate_rounds_retention_and_peak_factor(self) -> None:
        inputs = Assumptions(1e6, 10, 500, retention_years=2.6, peak_factor=2.6)
        rounded = Assumptions(1e6, 10, 500, retention_years=3, peak_factor=3)
        self.assertEqual(estimate(inputs, rough=True), estimate(rounded, rough=True))
        self.assertNotEqual(estimate(inputs), estimate(rounded))

    def test_the_rough_estimate_stays_within_the_right_order_of_magnitude(self) -> None:
        exact, rough = estimate(SHORTENER), estimate(SHORTENER, rough=True)
        for name in ("writes_per_second", "reads_per_second", "peak_reads_per_second",
                     "storage_bytes"):
            with self.subTest(name=name):
                ratio = getattr(rough, name) / getattr(exact, name)
                self.assertTrue(0.5 < ratio < 2, ratio)

    def test_assumptions_must_be_positive(self) -> None:
        nan, inf = float("nan"), float("inf")
        for bad in ({"writes_per_day": 0}, {"bytes_per_record": -1}, {"peak_factor": 0},
                    {"reads_per_write": nan}, {"writes_per_day": inf}, {"retention_years": True}):
            values = {"writes_per_day": 1e6, "reads_per_write": 10, "bytes_per_record": 100,
                      "retention_years": 1, **bad}
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                estimate(Assumptions(**values))  # type: ignore[arg-type]


class QueueTest(unittest.TestCase):
    def test_p99_covers_at_least_99_percent_of_requests(self) -> None:
        # Arrivals 2 s apart, each taking 1 s except the last, which takes 10 s.
        for requests, expected in ((2, 10), (99, 10), (100, 1)):
            with self.subTest(requests=requests):
                rng = Mock(spec=random.Random)
                rng.expovariate.side_effect = [2, 1] * (requests - 1) + [2, 10]
                stats = simulate_servers(1, 1, 1, requests, rng)
                self.assertEqual(stats.p99_latency, expected)

    def test_littles_law_holds_for_any_load(self) -> None:
        # The property the chapter teaches: in flight = arrival rate x time in the system,
        # measured independently from the events, whatever the load and pool size.
        for seed, (rate, work, workers) in enumerate([(50, 0.01, 1), (800, 0.01, 10),
                                                      (900, 0.02, 20), (40, 0.5, 30)]):
            stats = simulate_servers(rate, work, workers, 10_000, random.Random(seed))
            with self.subTest(rate=rate, workers=workers):
                predicted = stats.arrival_rate * stats.average_latency
                self.assertAlmostEqual(stats.average_in_flight / predicted, 1, delta=0.03)

    def test_utilization_is_the_offered_work_per_worker(self) -> None:
        stats = simulate_servers(600, 0.01, 10, 20_000, random.Random(3))
        self.assertAlmostEqual(stats.utilization, 0.6, delta=0.03)

    def test_utilization_counts_busy_workers_not_the_queue(self) -> None:
        # At 95% busy one worker has a long queue, but it can't be more than 100% busy.
        stats = simulate_servers(95, 0.01, 1, 20_000, random.Random(8))
        self.assertAlmostEqual(stats.utilization, 0.95, delta=0.03)

    def test_a_short_run_is_measured_only_while_traffic_is_steady(self) -> None:
        # 2,000 requests of 1 s each: the empty start and the final drain are a big share of
        # this run, so measuring through them would miss Little's Law by several percent.
        stats = simulate_servers(100, 1.0, 200, 2_000, random.Random(7))
        predicted = stats.arrival_rate * stats.average_latency
        self.assertAlmostEqual(stats.average_in_flight / predicted, 1, delta=0.03)
        self.assertAlmostEqual(stats.utilization, 0.5, delta=0.03)

    def test_one_worker_follows_the_textbook_curve(self) -> None:
        # For one worker with these random arrivals and work times, theory says
        # latency = work / (1 - busy): 2x at 50%, 5x at 80%.
        for busy, expected in ((0.5, 2.0), (0.8, 5.0)):
            stats = simulate_servers(busy / 0.01, 0.01, 1, 30_000, random.Random(4))
            with self.subTest(busy=busy):
                self.assertAlmostEqual(stats.average_latency / 0.01 / expected, 1, delta=0.15)

    def test_a_bigger_pool_waits_less_at_the_same_utilization(self) -> None:
        single = simulate_servers(90, 0.01, 1, 20_000, random.Random(5))
        pool = simulate_servers(90 * 16, 0.01, 16, 20_000, random.Random(5))
        self.assertLess(pool.average_latency * 3, single.average_latency)

    def test_bad_queue_settings_are_rejected(self) -> None:
        nan, inf = float("nan"), float("inf")
        for args in ((0, 0.01, 1, 10), (10, 0, 1, 10), (10, 0.01, 0, 10), (10, 0.01, 1, 0),
                     (10, 0.01, 1, 1), (nan, 0.01, 1, 10), (10, inf, 1, 10), (True, 0.01, 1, 10),
                     (10, 0.01, 1.5, 10), (10, 0.01, True, 10), (10, 0.01, 1, 2.5),
                     (10, 0.01, 1, True)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                simulate_servers(*args, random.Random(0))  # type: ignore[arg-type]


class PlanningTest(unittest.TestCase):
    def test_workers_needed_adds_headroom_and_rounds_up(self) -> None:
        self.assertEqual(workers_needed(100, 0.1, 1.0), 10)
        self.assertEqual(workers_needed(100, 0.1, 0.5), 20)
        self.assertEqual(workers_needed(100, 0.1, 0.7), 15)  # 14.29 workers: you can't run 0.29

    def test_workers_needed_uses_exact_decimal_inputs(self) -> None:
        for args, expected in (
            ((7, 0.1, 0.7), 1),
            ((14, 0.1, 0.7), 2),
            ((3, 0.2, 0.6), 1),
            ((1, 0.7000000000000001, 0.7), 2),
        ):
            with self.subTest(args=args):
                self.assertEqual(workers_needed(*args), expected)

    def test_planned_workers_really_run_near_the_target(self) -> None:
        workers = workers_needed(1_000, 0.02, 0.7)
        stats = simulate_servers(1_000, 0.02, workers, 20_000, random.Random(6))
        self.assertLessEqual(stats.utilization, 0.72)

    def test_bad_plans_are_rejected(self) -> None:
        for args in ((0, 0.1, 0.7), (100, 0, 0.7), (100, 0.1, 0), (100, 0.1, 1.5)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                workers_needed(*args)

    def test_human_units(self) -> None:
        self.assertEqual(human(39), "39")
        self.assertEqual(human(3_858), "3.9 K")
        self.assertEqual(human(3.04e12, "B"), "3.0 TB")
        self.assertEqual(human(6e9), "6.0 B")
        self.assertEqual(human(999), "999")

    def test_human_promotes_units_after_rounding(self) -> None:
        self.assertEqual(human(999.4), "999")
        self.assertEqual(human(999.6), "1.0 K")
        self.assertEqual(human(999_999), "1.0 M")
        self.assertEqual(human(999_999, "B"), "1.0 MB")
        self.assertEqual(human(-999_999), "-1.0 M")


if __name__ == "__main__":
    unittest.main()
