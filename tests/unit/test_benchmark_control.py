"""The control part of the benchmark runs any read-and-write cycle, in real time."""

import threading
import time

import pytest

from pydaq.utils.benchmark import benchmark_control


def test_a_one_millisecond_cycle_gets_a_period_that_it_keeps():
    result = benchmark_control(lambda: time.sleep(0.001), threading.Event(), probe_s=0.2, check_s=0.2)
    assert result.round_trip.median >= 0.001
    assert result.ts in (0.002, 0.005, 0.01)
    assert result.checks[-1].ok and result.checks[-1].ts == result.ts
    assert len(result.latencies) == result.round_trip.cycles  # kept for the histogram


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
