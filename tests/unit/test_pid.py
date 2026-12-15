import numpy as np
import pytest

from pydaq.pid_control import PIDControl


@pytest.mark.parametrize(
    "gains, outputs",
    [
        ((2, 0, 0), [2.0, 1.0, 0.0]),
        ((0, 2, 0), [1.0, 1.5, 1.5]),
        ((0, 0, 1), [2.0, -1.0, -1.0]),
        ((2, 2, 1), [5.0, 1.5, 0.5]),
    ],
)
def test_update_hand_computed(gains, outputs):
    pid = PIDControl(*gains, setpoint=1, period=0.5)
    results = [pid.update(y) for y in (0.0, 0.5, 1.0)]
    assert [u for u, _ in results] == outputs
    assert [e for _, e in results] == [1.0, 0.5, 0.0]


def _simulate(pid, steps):
    pid.simulate_system()
    return [pid.update_simulated_system() for _ in range(steps)]


def test_open_loop_simulation_matches_analytic_step():
    pid = PIDControl(0, 0, 0, numerator="1", denominator="s+0.2", period=0.5)
    pid.disturbe = -1  # constant 1 V input
    _simulate(pid, 20)
    t = np.arange(20) * 0.5
    np.testing.assert_allclose(pid.feedback_voltages, 5 * (1 - np.exp(-0.2 * t)), rtol=1e-6)


def test_open_loop_simulation_with_numerator_gain():
    pid = PIDControl(0, 0, 0, numerator="2", denominator="s+1", period=0.5)
    pid.disturbe = -1
    _simulate(pid, 20)
    t = np.arange(20) * 0.5
    np.testing.assert_allclose(pid.feedback_voltages, 2 * (1 - np.exp(-t)), rtol=1e-6)


def test_open_loop_simulation_second_order_plant():
    pid = PIDControl(0, 0, 0, numerator="2", denominator="s**2+3*s+2", period=0.25)
    pid.disturbe = -1
    _simulate(pid, 20)
    t = np.arange(20) * 0.25
    expected = 1 - 2 * np.exp(-t) + np.exp(-2 * t)
    np.testing.assert_allclose(pid.feedback_voltages, expected, rtol=1e-5, atol=1e-6)


def test_simulated_system_uses_current_feedback():
    """Error at step k must use calibrated feedback from step k, not step k-1 (B56)."""
    pid = PIDControl(1, 0, 0, setpoint=2.0, numerator="1", denominator="s+1", period=0.5)
    steps = _simulate(pid, 5)
    for fb_cal, err, sp, _ in steps:
        assert err == pytest.approx(sp - fb_cal)


def test_closed_loop_reaches_setpoint():
    pid = PIDControl(0.5, 0.1, 0, setpoint=1, period=1)
    feedback, error, setpoint, control = _simulate(pid, 200)[-1]
    assert feedback == pytest.approx(1, rel=0.02) and error == pytest.approx(0, abs=0.02)
    assert setpoint == 1 and control == pytest.approx(0.2, rel=0.02)
    assert len(pid.controls_voltages) == len(pid.feedback_voltages) == 200
