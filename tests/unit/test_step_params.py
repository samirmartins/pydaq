"""Ziegler-Nichols reaction-curve tuning on a synthetic first-order-plus-dead-time response."""

import numpy as np
import pytest

from pydaq.open_loop_experiment import OpenLoopExperiment

K, TAU, THETA, STEP = 1.0, 2.0, 0.5, 1.0
TIME = np.arange(0, 20, 0.01)


def fopdt(amplitude):
    delayed = np.clip(TIME - STEP - THETA, 0, None)
    return K * amplitude * (1 - np.exp(-delayed / TAU))


def ziegler_nichols(kind):
    base = TAU / (K * THETA)
    kp = base * (1.0, 0.9, 1.2)[kind]
    ki = (0, kp / (THETA / 0.3), kp / (2 * THETA))[kind]
    kd = (0, 0, kp * 0.5 * THETA)[kind]
    return kp, ki, kd


def tune_with_limits(low, high):
    return OpenLoopExperiment().get_parameters(TIME, fopdt(1), STEP, 2, low, high, "a0")[:3]


def tune(kind, amplitude):
    return OpenLoopExperiment().get_parameters(
        TIME, fopdt(amplitude), STEP, kind, 0, amplitude, "a0"
    )


@pytest.mark.parametrize("kind", [0, 1, 2])
def test_gains_unit_step(kind):
    *gains, tangent = tune(kind, 1)
    np.testing.assert_allclose(gains, ziegler_nichols(kind), rtol=0.1)
    assert TIME[np.argmin(np.abs(tangent))] == pytest.approx(STEP + THETA, abs=0.1)


@pytest.mark.parametrize("name, code", [("P", 0), ("PI", 1), ("PID", 2)])
def test_controller_type_accepts_its_name(name, code):
    assert tune(name, 1)[:3] == tune(code, 1)[:3]


def test_gains_do_not_depend_on_step_amplitude():
    np.testing.assert_allclose(tune(2, 5)[:3], ziegler_nichols(2), rtol=0.1)


@pytest.mark.parametrize(
    "time, values",
    [([0, 1], [0, 1]), (TIME, fopdt(1)[::-1])],
    ids=["two-samples", "decreasing"],
)
def test_invalid_response_gives_zero_gains(time, values):
    assert OpenLoopExperiment().get_parameters(time, values, 0, 2, 0, 1, "a0")[:3] == (0, 0, 0)


def test_flat_response_gives_zero_gains():
    gains = OpenLoopExperiment().get_parameters(TIME, np.ones_like(TIME), STEP, 2, 0, 1, "a0")[:3]
    assert gains == (0, 0, 0)


def test_zero_amplitude_step_gives_zero_gains():
    assert tune_with_limits(0, 0) == (0, 0, 0)


def test_tuning_requires_samples_after_the_step():
    step = OpenLoopExperiment()
    with pytest.warns(UserWarning, match="no samples were recorded after the step"):
        *gains, tangent = step.get_parameters([0, 1, 2, 3], [0, 0, 1, 1.2], 10, 0, 0, 1, "a0")
    assert gains == [0, 0, 0]
    assert len(tangent) == 4


@pytest.mark.parametrize("window", [2, 7, 8])
def test_max_derivative_index(window):
    time = np.linspace(-5, 5, 101)
    idx, derivative = OpenLoopExperiment().get_max_derivative_idx(time, np.tanh(time), -5, window)
    assert time[idx] == pytest.approx(0, abs=0.11) and len(derivative) == 101


def test_max_derivative_after_the_record():
    assert OpenLoopExperiment().get_max_derivative_idx(TIME, fopdt(1), 100)[0] == 0


@pytest.mark.parametrize(
    "t, y",
    [
        ([], []),
        ([0.0], [1.0]),
        ([0.0, 1.0], [0.0, 1.0]),
        ([0.0, 0.0, 0.0, 0.0], [0.0, 1.0, 2.0, 3.0]),
    ],
    ids=["n0", "n1", "n2", "duplicate-timestamps"],
)
def test_get_parameters_handles_too_few_samples_and_duplicate_timestamps(t, y):
    """get_parameters must return (0, 0, 0) without crashing or returning NaN (B53)."""
    kp, ki, kd, tangent = OpenLoopExperiment().get_parameters(t, y, 0.0, 2, 0.0, 5.0, "a0")
    assert (kp, ki, kd) == (0, 0, 0)
    assert len(tangent) == len(y)


@pytest.mark.parametrize("delay", [0.08, 3.0])
def test_warns_when_reaction_curve_ratio_is_outside_ziegler_nichols_range(delay):
    values = 1 - np.exp(-np.clip(TIME - STEP - delay, 0, None) / TAU)
    step = OpenLoopExperiment()
    with pytest.warns(UserWarning, match=r"L/T.*outside.*0\.1.*1"):
        kp, ki, kd, _ = step.get_parameters(TIME, values, STEP, "PID", 0, 1, "A0")
    assert kp > 0 and ki > 0 and kd > 0
    assert "L/T" in step.pid_tuning_notice


def test_a_sparse_step_keeps_the_previous_approximation_and_warns():
    time = np.arange(7.0)
    applied_at = 3.002
    response = 5 * -np.expm1(-np.maximum(time - applied_at, 0) / 0.044)
    step = OpenLoopExperiment()
    with pytest.warns(UserWarning, match="too few samples through the step transient"):
        kp, ki, kd, _ = step.get_parameters(time, response, applied_at, "PID", 0, 5, "ai0")
    assert (kp, ki, kd) == pytest.approx((1.20080053, 0.20026693, 1.8))


@pytest.mark.parametrize("perturbation", [0, 1e-9])
def test_tangent_uses_the_previous_post_step_baseline(perturbation):
    time = np.arange(0.0, 6.0, 0.1)
    applied_at, response_onset = 1.03, 1.05
    response = 2 + np.clip(2 * (time - response_onset), 0, 3)
    response[24] += perturbation  # Selects the other maximum slope in the near tie.
    step = OpenLoopExperiment()
    with pytest.warns(UserWarning, match="L/T"):
        kp, _, kd, tangent = step.get_parameters(time, response, applied_at, "PID", 0, 3, "ai0")
    assert kp > 0
    crossing_time = applied_at + 2 * kd / kp
    post_step_baseline = response[time >= applied_at].min()
    assert np.interp(crossing_time, time, tangent) == pytest.approx(post_step_baseline)


def test_three_point_step_cannot_infer_a_delay_from_falling_post_step_samples():
    step = OpenLoopExperiment()
    kp, ki, kd, tangent = step.get_parameters(
        [0.0, 1.0, 2.0], [0.0, 3.0, 2.0], 1.5, "PID", 0.0, 1.0, "ai0"
    )
    assert (kp, ki, kd) == (0.0, 0.0, 0.0)
    np.testing.assert_allclose(tangent, [2.0, 2.0, 2.0])


def test_plot_tuning_tangent_clamps_start_to_step_time():
    captured = {}

    class DummyPlot:
        def update_curve(self, cid, x, y, **kwargs):
            captured[cid] = (np.asarray(x), np.asarray(y))

    t = np.array([0.0, 0.49, 0.50, 0.55, 0.60])
    tangent = np.array([-49.0, -0.5, 0.5, 5.5, 10.5])  # crosses y=0 at t=0.495 < step_time=0.50
    response = np.array([0.0, 0.0, 0.0, 4.5, 5.0])
    OpenLoopExperiment._plot_tuning_tangent(DummyPlot(), t, tangent, response, step_time=0.50)
    x_tan, y_tan = captured["tan"]
    assert x_tan[0] == pytest.approx(0.50)
    assert y_tan[0] == pytest.approx(0.5)
    assert y_tan[1] == pytest.approx(5.0)
