"""What the Performance Benchmark concludes from the times it measures."""

import numpy as np
import pytest

from pydaq.utils.benchmark import (
    evaluate_schedule,
    keeps_rate,
    measured_rate,
    nice_period,
    recommend_control_period,
    summarize_round_trip,
)


@pytest.mark.parametrize(
    "seconds, expected",
    [(0.0013, 0.002), (0.002, 0.002), (0.0021, 0.005), (0.006, 0.01), (7e-5, 1e-4), (1.0, 1.0)],
)
def test_periods_are_rounded_up_to_values_people_type(seconds, expected):
    assert nice_period(seconds) == expected


def test_round_trip_summary():
    summary = summarize_round_trip(np.linspace(0.001, 0.002, 101))
    assert summary.cycles == 101
    assert summary.median == pytest.approx(0.0015)
    assert summary.p99 == pytest.approx(0.00199)
    assert summary.worst == pytest.approx(0.002)


def test_one_pause_of_the_computer_does_not_decide_the_period():
    latencies = np.r_[np.full(999, 0.001), 0.05]
    assert recommend_control_period(summarize_round_trip(latencies)) == 0.002


def test_recommended_period_leaves_room_over_the_slow_cycles():
    latencies = np.full(1000, 0.0015)
    assert recommend_control_period(summarize_round_trip(latencies)) == 0.005


def test_a_fast_board_gets_a_period_below_one_millisecond():
    assert recommend_control_period(summarize_round_trip(np.full(100, 1e-5))) == 2e-5


def test_cycles_that_end_on_time_pass():
    starts = np.arange(100) * 0.01 + 0.0001
    check = evaluate_schedule(starts, starts + 0.002, ts=0.01)
    assert check.ok and check.late == 0 and check.cycles == 100
    assert check.jitter == pytest.approx(0.0001)


def test_more_than_one_percent_of_late_cycles_fails():
    starts = np.arange(100) * 0.01
    ends = starts + 0.002
    ends[:2] += 0.01  # two cycles end after the next one should start
    check = evaluate_schedule(starts, ends, ts=0.01)
    assert check.late == pytest.approx(0.02) and not check.ok


def test_a_check_without_cycles_fails():
    assert not evaluate_schedule(np.array([]), np.array([]), ts=0.01).ok


def test_rate_from_arrivals():
    assert measured_rate([(0.0, 0), (1.0, 500)]) == 500
    assert measured_rate([(0.0, 0)]) is None
    assert keeps_rate(960, 1000) and not keeps_rate(900, 1000)


def test_control_load_does_the_work_of_one_lqr_cycle_and_writes_zero():
    from pydaq.utils.benchmark import ControlLoad

    load = ControlLoad(n_inputs=2, n_outputs=1)
    assert load([2.5, 1.0]) == [0.0]
    assert load([2.4, 1.1]) == [0.0]
    times, values = load.buffer.to_dict_lists()
    assert (
        values["x:0"] == [2.5, 2.4] and values["e:1"] == [1.0, 1.1] and values["u:0"] == [0.0, 0.0]
    )
