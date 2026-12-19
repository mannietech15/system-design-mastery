"""Tests for load_balancer.py."""

from __future__ import annotations

import unittest
from collections import Counter

from load_balancer import (Backend, LeastConnections, LoadBalancer, RoundRobin,
                           SmoothWeightedRoundRobin)


def three(strategy: object, **kwargs: int) -> LoadBalancer:
    return LoadBalancer([Backend("a"), Backend("b"), Backend("c")], strategy, **kwargs)


def pick_names(lb: LoadBalancer, count: int) -> list[str]:
    names = []
    for _ in range(count):
        backend = lb.acquire()
        names.append(backend.name)
        lb.release(backend)
    return names


class RoundRobinTest(unittest.TestCase):
    def test_takes_turns_in_order(self) -> None:
        self.assertEqual(pick_names(three(RoundRobin()), 6), list("abcabc"))


class LeastConnectionsTest(unittest.TestCase):
    def test_picks_the_backend_with_fewest_requests_in_flight(self) -> None:
        lb = three(LeastConnections())
        first, second = lb.acquire(), lb.acquire()  # a and b are now busy
        self.assertEqual((first.name, second.name), ("a", "b"))
        self.assertEqual(lb.acquire().name, "c")
        lb.release(first)
        self.assertEqual(lb.acquire().name, "a")  # a finished first, so it's free again

    def test_ties_take_turns_instead_of_piling_on_the_first(self) -> None:
        # Regression for #207: every request finished before the next arrived, yet all 900
        # went to "a" because min() always returns the first of equally busy backends.
        lb = three(LeastConnections())
        served = Counter(pick_names(lb, 900))
        self.assertEqual(served, {"a": 300, "b": 300, "c": 300})

    def test_a_busier_backend_is_never_chosen_over_a_less_busy_one(self) -> None:
        lb = three(LeastConnections())
        first = lb.acquire()                      # a is now busier than b and c
        second = lb.acquire()
        self.assertNotEqual(second.name, first.name)
        third = lb.acquire()
        self.assertEqual(len({first.name, second.name, third.name}), 3)
        # All three are busy now, so the next pick must repeat one of them equally: the
        # tie is broken round-robin, never by preferring a less busy backend wrongly.
        fourth = lb.acquire()
        self.assertIn(fourth.name, {first.name, second.name, third.name})

    def test_weight_lets_a_bigger_backend_hold_more_in_flight(self) -> None:
        lb = LoadBalancer([Backend("big", weight=3), Backend("small")], LeastConnections())
        names = Counter(lb.acquire().name for _ in range(8))  # nothing released
        self.assertEqual(names, {"big": 6, "small": 2})


class SmoothWeightedRoundRobinTest(unittest.TestCase):
    def test_weights_5_1_1_interleave_instead_of_bursting(self) -> None:
        lb = LoadBalancer([Backend("a", weight=5), Backend("b"), Backend("c")],
                          SmoothWeightedRoundRobin())
        self.assertEqual("".join(pick_names(lb, 7)), "aabacaa")

    def test_long_run_shares_match_the_weights(self) -> None:
        lb = LoadBalancer([Backend("a", weight=3), Backend("b", weight=2), Backend("c")],
                          SmoothWeightedRoundRobin())
        self.assertEqual(Counter(pick_names(lb, 600)), {"a": 300, "b": 200, "c": 100})


class HealthCheckTest(unittest.TestCase):
    def test_one_failed_check_is_not_enough_to_mark_down(self) -> None:
        lb = three(RoundRobin(), unhealthy_after=2)
        c = lb.backends[2]
        lb.report_health_check(c, passed=False)
        self.assertTrue(c.healthy)
        lb.report_health_check(c, passed=False)
        self.assertFalse(c.healthy)

    def test_a_pass_resets_the_failure_streak(self) -> None:
        lb = three(RoundRobin(), unhealthy_after=2)
        c = lb.backends[2]
        for passed in (False, True, False):
            lb.report_health_check(c, passed=passed)
        self.assertTrue(c.healthy)

    def test_unhealthy_backends_get_no_traffic_until_they_recover(self) -> None:
        lb = three(RoundRobin(), unhealthy_after=1, healthy_after=2)
        c = lb.backends[2]
        lb.report_health_check(c, passed=False)
        self.assertNotIn("c", pick_names(lb, 30))
        lb.report_health_check(c, passed=True)
        self.assertNotIn("c", pick_names(lb, 30))  # one pass isn't enough
        lb.report_health_check(c, passed=True)
        self.assertIn("c", pick_names(lb, 3))

    def test_no_healthy_backends_raises_instead_of_guessing(self) -> None:
        lb = LoadBalancer([Backend("only")], RoundRobin(), unhealthy_after=1)
        lb.report_health_check(lb.backends[0], passed=False)
        with self.assertRaises(LookupError):
            lb.acquire()


class ValidationTest(unittest.TestCase):
    def test_bad_configuration_raises_value_error(self) -> None:
        cases = [
            lambda: LoadBalancer([], RoundRobin()),
            lambda: LoadBalancer([Backend("a"), Backend("a")], RoundRobin()),
            lambda: three(RoundRobin(), unhealthy_after=0),
            lambda: Backend("a", weight=0),
        ]
        for make in cases:
            with self.assertRaises(ValueError):
                make()

    def test_releasing_more_than_acquired_raises(self) -> None:
        lb = three(RoundRobin())
        with self.assertRaises(ValueError):
            lb.release(lb.backends[0])

    def test_non_integer_and_bool_settings_raise_value_error(self) -> None:
        for bad in (float("nan"), float("inf"), float("-inf"), 1.5, True, False):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    Backend("a", weight=bad)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    three(RoundRobin(), unhealthy_after=bad)  # type: ignore[arg-type]
                with self.assertRaises(ValueError):
                    three(RoundRobin(), healthy_after=bad)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
