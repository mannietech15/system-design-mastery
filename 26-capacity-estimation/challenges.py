"""Challenges for chapter 26. Run with:  python challenges.py

These tests fail until you build the features they describe. Edit capacity.py.
Hints are in the README's "Challenges" section.

Challenge 1 - Bandwidth.
    Add peak_bandwidth(assume: Assumptions) -> float: bytes per second the servers send at
    peak, if every read returns one whole record. For the URL shortener (7,716 peak reads a
    second, 500 bytes each) that's about 3.9 MB/s.

Challenge 2 - Little's Law, backwards.
    Add max_qps(workers: int, seconds_per_request: float, target_utilization: float = 0.7)
    -> float: the most requests per second a pool can take while staying at the target.
    It must agree with workers_needed: max_qps(workers_needed(q, t, u), t, u) >= q.
    Raise ValueError for workers < 1, seconds_per_request <= 0, or a target outside (0, 1].
"""

from __future__ import annotations

import unittest

import capacity as cap

SHORTENER = cap.Assumptions(writes_per_day=100e6 / 30, reads_per_write=100,
                            bytes_per_record=500, retention_years=5)


class Challenge1Bandwidth(unittest.TestCase):
    def test_peak_bandwidth_is_peak_reads_times_record_size(self) -> None:
        peak_reads = cap.estimate(SHORTENER).peak_reads_per_second
        self.assertAlmostEqual(cap.peak_bandwidth(SHORTENER), peak_reads * 500)

    def test_bigger_records_need_more_bandwidth(self) -> None:
        images = cap.Assumptions(1e6, 50, 200_000, 1)
        self.assertEqual(cap.human(cap.peak_bandwidth(images), "B"), "231.5 MB")


class Challenge2MaxQps(unittest.TestCase):
    def test_a_pool_at_its_target(self) -> None:
        self.assertAlmostEqual(cap.max_qps(10, 0.1, 1.0), 100)
        self.assertAlmostEqual(cap.max_qps(221, 0.02, 0.7), 7_735)

    def test_it_agrees_with_workers_needed(self) -> None:
        for qps, seconds, target in ((7_716, 0.02, 0.7), (40, 1.5, 0.5), (1, 0.001, 0.9)):
            workers = cap.workers_needed(qps, seconds, target)
            with self.subTest(qps=qps):
                self.assertGreaterEqual(cap.max_qps(workers, seconds, target), qps)
                if workers > 1:  # one worker fewer must fall short, or workers_needed overshot
                    self.assertLess(cap.max_qps(workers - 1, seconds, target), qps)

    def test_bad_pools_are_rejected(self) -> None:
        for args in ((0, 0.1, 0.7), (10, 0, 0.7), (10, 0.1, 0), (10, 0.1, 1.2)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                cap.max_qps(*args)


if __name__ == "__main__":
    unittest.main()
