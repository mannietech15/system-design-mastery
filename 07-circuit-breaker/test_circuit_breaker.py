"""Tests for circuit_breaker.py. Time is a FakeClock moved by hand."""

from __future__ import annotations

import asyncio
import unittest

from circuit_breaker import CircuitBreaker, CircuitOpenError, State


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def boom() -> None:
    raise ConnectionError("dependency down")


class CircuitBreakerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.breaker = CircuitBreaker(window_size=4, minimum_calls=4, failure_rate_threshold=0.5,
                                      open_seconds=10, half_open_trials=2, clock=self.clock)

    def fail(self, times: int) -> None:
        for _ in range(times):
            with self.assertRaises(ConnectionError):
                self.breaker.call(boom)

    def succeed(self, times: int) -> None:
        for _ in range(times):
            self.assertEqual(self.breaker.call(lambda: "ok"), "ok")

    def trip(self) -> None:
        self.fail(4)
        self.assertIs(self.breaker.state, State.OPEN)

    def test_starts_closed_and_passes_results_and_errors_through(self) -> None:
        self.assertIs(self.breaker.state, State.CLOSED)
        self.succeed(1)
        self.fail(1)  # the caller sees the real exception, not a wrapper

    def test_does_not_trip_before_minimum_calls(self) -> None:
        self.fail(3)
        self.assertIs(self.breaker.state, State.CLOSED)

    def test_trips_when_failure_rate_reaches_threshold(self) -> None:
        self.succeed(2)
        self.fail(2)  # 2 of 4 = 50%
        self.assertIs(self.breaker.state, State.OPEN)

    def test_old_failures_slide_out_of_the_window(self) -> None:
        self.fail(1)
        self.succeed(3)  # 1 of 4 = 25%
        self.succeed(1)  # the failure slides out: 0 of 4
        self.fail(1)  # 1 of 4 again
        self.assertIs(self.breaker.state, State.CLOSED)

    def test_open_fails_fast_without_calling_the_function(self) -> None:
        self.trip()
        calls = []
        with self.assertRaises(CircuitOpenError):
            self.breaker.call(lambda: calls.append(1))
        self.assertEqual(calls, [])

    def test_after_the_pause_it_half_opens_and_limits_trial_calls(self) -> None:
        self.trip()
        self.clock.now = 10
        self.assertIs(self.breaker.state, State.HALF_OPEN)
        self.breaker.acquire()
        self.breaker.acquire()
        with self.assertRaises(CircuitOpenError):
            self.breaker.acquire()  # only 2 trials at once

    def test_successful_trials_close_it(self) -> None:
        self.trip()
        self.clock.now = 10
        self.succeed(2)
        self.assertIs(self.breaker.state, State.CLOSED)
        self.fail(3)  # counting starts fresh after closing
        self.assertIs(self.breaker.state, State.CLOSED)

    def test_a_failed_trial_reopens_it_and_restarts_the_pause(self) -> None:
        self.trip()
        self.clock.now = 10
        self.fail(1)
        self.assertIs(self.breaker.state, State.OPEN)
        self.clock.now = 19.9
        self.assertIs(self.breaker.state, State.OPEN)
        self.clock.now = 20
        self.assertIs(self.breaker.state, State.HALF_OPEN)

    def test_cancelled_trial_reopens_and_allows_later_probes(self) -> None:
        self.trip()
        self.clock.now = 10

        def cancel() -> None:
            raise asyncio.CancelledError

        with self.assertRaises(asyncio.CancelledError):
            self.breaker.call(cancel)
        assert self.breaker.state is State.OPEN, self.breaker.state
        self.clock.now = 20
        self.succeed(2)
        self.assertIs(self.breaker.state, State.CLOSED)

    def test_results_from_before_a_state_change_are_ignored(self) -> None:
        slow = self.breaker.acquire()  # a slow call started while closed
        self.trip()
        self.clock.now = 10
        self.assertIs(self.breaker.state, State.HALF_OPEN)
        self.breaker.release(slow, failed=True)  # it finally fails, but it's old news
        self.assertIs(self.breaker.state, State.HALF_OPEN)

    def test_releasing_a_trial_permit_twice_counts_it_once(self) -> None:
        self.trip()
        self.clock.now = 10
        permit = self.breaker.acquire()  # one trial call of the two required
        self.breaker.release(permit, failed=False)
        with self.assertRaises(ValueError):
            self.breaker.release(permit, failed=False)
        self.assertIs(self.breaker.state, State.HALF_OPEN)  # one success is not two

    def test_releasing_a_closed_permit_twice_counts_it_once(self) -> None:
        permit = self.breaker.acquire()
        self.breaker.release(permit, failed=True)
        with self.assertRaises(ValueError):
            self.breaker.release(permit, failed=True)
        self.fail(2)  # 3 failures in all: still below minimum_calls=4
        self.assertIs(self.breaker.state, State.CLOSED)

    def test_transitions_are_recorded_with_reasons(self) -> None:
        self.trip()
        at, old, new, reason = self.breaker.transitions[0]
        self.assertEqual((at, old, new), (0.0, State.CLOSED, State.OPEN))
        self.assertIn("4 of last 4", reason)

    def test_bad_configuration_raises(self) -> None:
        nan = float("nan")
        for kwargs in ({"window_size": 3, "minimum_calls": 5}, {"minimum_calls": 0},
                       {"minimum_calls": nan}, {"failure_rate_threshold": 0},
                       {"failure_rate_threshold": 1.5}, {"failure_rate_threshold": nan},
                       {"open_seconds": 0}, {"open_seconds": nan},
                       {"half_open_trials": 0}, {"half_open_trials": nan}):
            with self.subTest(**kwargs):
                with self.assertRaises(ValueError):
                    CircuitBreaker(**kwargs)

    def test_counts_must_be_whole_numbers(self) -> None:
        # half_open_trials=1.5 counts down 1.5, 0.5, -0.5... and never hits 0, so half-open
        # lets every call through and never closes. bool is an int subclass: reject it too.
        for name, value, extra in (("half_open_trials", 1.5, {}),
                                   ("half_open_trials", True, {}),
                                   ("minimum_calls", 2.5, {}),
                                   ("minimum_calls", True, {}),
                                   ("window_size", 10.5, {}),
                                   ("window_size", True, {"minimum_calls": 1})):
            with self.subTest(**{name: value}):
                with self.assertRaises(ValueError) as caught:
                    CircuitBreaker(**{name: value}, **extra)
                self.assertIn(f"{name} must be a whole number >= 1, got {value!r}",
                              str(caught.exception))


if __name__ == "__main__":
    unittest.main()
