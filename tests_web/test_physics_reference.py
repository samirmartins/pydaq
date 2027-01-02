"""Independent numeric references for the four virtual benches."""
import math

import numpy as np
import pytest
from scipy.integrate import solve_ivp

from virtual_lab.sim_web.plants import create_plant


def test_delayed_rc_matches_closed_form_at_coarse_sampling():
    rc = create_plant("rc_two_stage")
    for k in range(1, 21):
        t = k * .1 - .06
        expected = 3 * (1 - (.484*np.exp(-t/.484) - .22*np.exp(-t/.22)) / (.484-.22))
        assert rc.step(3, .1)["ch0"] == pytest.approx(expected, abs=2e-7)


def test_thermal_energy_balance_and_delay():
    plant = create_plant("thermal_rig")

    def rhs(t, temp):
        return (32 - (temp-25)/2.8 - 6.5e-10*((temp+273.15)**4 - 298.15**4))/0.7

    ref = solve_ivp(rhs, (0., 60.), [25.], rtol=1e-11, atol=1e-12, dense_output=True)
    for k in range(1, 121):
        measured = plant.step(5, .5)["physical"]["temp_delayed_c"]
        assert measured == pytest.approx(ref.sol(k*.5-.18)[0], abs=1e-7)


def test_motor_transient_and_equilibrium():
    motor = create_plant("dc_motor")

    def rhs(t, state):
        i, w = state
        return [(7.2-2.4*i-.095*w)/.005,
                (.3325*math.tanh(i/3.5)-.0012*w-.025*math.tanh(4*w))/.0022]

    times = np.arange(1, 401)*.02
    ref = solve_ivp(rhs, (0., 8.), [0., 0.], t_eval=times, rtol=1e-10, atol=1e-11)
    actual = [motor.step(3, .02)["states"] for _ in times]
    np.testing.assert_allclose(actual, ref.y.T, atol=2e-4)
    assert actual[-1][1]*.045 == pytest.approx(motor.static_curve([3])[0], abs=1e-5)


def test_solenoid_convergence_and_hysteresis(monkeypatch):
    def trajectory(h):
        plant = create_plant("solenoid_hysteresis")
        monkeypatch.setattr(plant, "_max_substep", lambda: h)
        levels = [1., 2., 3., 4., 3., 2., 1.]
        return np.asarray([plant.step(v, .4)["states"] for v in levels])

    rough, fine, ref = (trajectory(h) for h in [.002, .001, .00025])
    assert np.linalg.norm(fine-ref) < np.linalg.norm(rough-ref)
    assert ref[5,1] > ref[1,1]
    assert np.max(abs(rough[:,1] - ref[:,1])) < .0001


@pytest.mark.parametrize("family,drive", [("arduino", 2.5), ("nidaq", 5.)])
def test_thermal_sensor_reaches_two_percent_band_after_six_seconds(family, drive):
    plant = create_plant("thermal_rig")
    target = plant.static_curve([drive], board_family=family)[0]
    assert target == pytest.approx(.924, abs=.001)
    samples = [plant.step(drive, .02, board_family=family)["ch0"] for _ in range(500)]
    assert samples[:9] == pytest.approx([0.] * 9)
    assert samples[299] < .98 * target
    assert all(.98 * target <= y <= target for y in samples[329:])
