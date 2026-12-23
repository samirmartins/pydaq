"""The control part of the benchmark runs any read-and-write cycle, in real time."""

import threading
import time

import pytest

from pydaq.utils import benchmark
from pydaq.utils.benchmark import PeriodCheck, benchmark_control, run_at_period
from pydaq.utils.timing import precise_sleep_until


def _wait(seconds):
    """Spend ``seconds`` even on Python 3.10/Windows, where ``time.sleep`` ticks at ~16 ms."""
    precise_sleep_until(time.perf_counter() + seconds)


def test_a_one_millisecond_cycle_gets_a_period_that_it_keeps():
    result = benchmark_control(lambda: _wait(0.001), threading.Event(), probe_s=0.2, check_s=0.2)
    assert result.round_trip.median >= 0.001
    assert result.ts in (0.002, 0.005, 0.01)
    assert result.checks[-1].ok and result.checks[-1].ts == result.ts
    assert len(result.latencies) == result.round_trip.cycles
    assert len(result.checks[-1].durations_s) == result.checks[-1].cycles


def test_the_probe_stops_after_enough_cycles():
    started = time.perf_counter()
    result = benchmark_control(lambda: None, threading.Event(), probe_s=60, check_s=0.05, max_cycles=500)
    assert result.round_trip.cycles == 500
    assert time.perf_counter() - started < 5


def test_a_period_that_fails_is_replaced_by_the_next_one():
    calls = []

    def cycle():
        calls.append(None)
        if len(calls) == 600:  # in the first check, long enough to make it fail
            time.sleep(0.05)

    result = benchmark_control(cycle, threading.Event(), probe_s=60, check_s=0.2, max_cycles=500)
    assert len(result.checks) >= 2 and not result.checks[0].ok
    assert result.checks[1].ts > result.checks[0].ts


def test_cancelling_gives_no_result():
    stop = threading.Event()
    calls = []

    def cycle():
        calls.append(None)
        if len(calls) == 50:
            stop.set()

    assert benchmark_control(cycle, stop, probe_s=0.2, check_s=0.2) is None


def test_a_board_that_stops_answering_ends_the_benchmark():
    def cycle():
        raise TimeoutError("The board did not answer.")

    with pytest.raises(TimeoutError):
        benchmark_control(cycle, threading.Event(), probe_s=0.2, check_s=0.2)


def passes_from(shortest, seconds=0.0):
    """A stand-in for the check at each period: it passes only from ``shortest`` up."""
    def check(cycle, ts, duration_s, stop_event):
        time.sleep(seconds)
        return PeriodCheck(ts=ts, cycles=10, late=0.0 if ts >= shortest else 1.0, jitter=0.0)
    return check


def test_periods_climb_as_many_steps_as_the_computer_needs(monkeypatch):
    monkeypatch.setattr(benchmark, "run_at_period", passes_from(0.05))
    result = benchmark_control(lambda: None, threading.Event(), probe_s=0.05, check_s=0.05)
    assert result.ts == 0.05 and len(result.checks) > 3
    assert all(not check.ok for check in result.checks[:-1])


def test_the_search_gives_up_after_its_time_budget(monkeypatch):
    monkeypatch.setattr(benchmark, "run_at_period", passes_from(10.0, seconds=0.1))
    started = time.perf_counter()
    result = benchmark_control(lambda: None, threading.Event(), probe_s=0.05, check_s=0.05, budget_s=0.5)
    assert result.ts is None and 3 <= len(result.checks) <= 7
    assert time.perf_counter() - started < 2


def test_a_check_that_can_no_longer_pass_ends_early():
    started = time.perf_counter()
    check = run_at_period(lambda: _wait(0.002), 0.001, 10.0, threading.Event())
    assert not check.ok and time.perf_counter() - started < 1
