"""Compare desktop-facing PID artifacts with the released native writer."""

import json
from types import SimpleNamespace

import numpy as np
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine
from pydaq.utils.base import Base


@pytest.mark.parametrize("family", ["arduino", "nidaq"])
@pytest.mark.parametrize("mode", ["hardware", "simulation"])
def test_pid_recording_can_be_reopened_without_losing_native_precision(family, mode, tmp_path):
    engine = WebSessionEngine()
    engine.select_board(family)
    period = .050000000123
    setup = dict(mode=mode, ts=period, type="P", kp=1, setpoint=20,
                 unit="Pressure (kPa)", calibration_equation_uv="2*x+5",
                 calibration_equation_vu="(x-5)/2")
    if mode == "simulation":
        setup.update(numerator="1", denominator="s+0.2")
    engine.pid_live_start(setup)
    first = engine.pid_live_step(dict(steps=4))
    engine.pid_live_update(dict(apply_at_cycle=5, setpoint=18))
    second = engine.pid_live_step(dict(steps=7))
    legacy = engine.pid_export({})
    desktop = engine.pid_export(dict(desktop=True))
    assert set(desktop) == {"time.dat", "measurement.dat", "tracking_error.dat",
                            "setpoint.dat", "control_action.dat", "timing.json"}
    for key, name in {"time": "time", "output": "measurement", "error": "tracking_error",
                      "setpoint": "setpoint", "control": "control_action"}.items():
        values = first[key] + second[key]
        target = tmp_path / f"{name}.dat"
        Base._save_data(SimpleNamespace(path=str(tmp_path)), values, target.name, raise_on_error=True)
        assert desktop[target.name] == target.read_text(encoding="utf-8")
        np.testing.assert_array_equal(np.loadtxt(target), values)
    np.testing.assert_array_equal(np.loadtxt(tmp_path / "time.dat"), np.arange(11) * period)
    assert legacy == engine.pid_export({})
    receipt = json.loads(desktop["timing.json"])
    assert receipt["source"] == "simulation"
    assert receipt["samples"] == 11


@pytest.mark.parametrize("bad_period", [0, -.05, float("nan"), float("inf")])
def test_pid_rejects_nonpositive_or_nonfinite_sampling_periods(bad_period):
    engine = WebSessionEngine()
    with pytest.raises(ValueError, match="period must be greater than 0 s"):
        engine.pid_live_start(dict(ts=bad_period, mode="simulation", numerator="1", denominator="s+0.2"))


@pytest.mark.parametrize("family", ["arduino", "nidaq"])
@pytest.mark.parametrize("ts", [.0005, .05])
def test_pid_uses_the_entered_period_for_the_released_calibrated_control_cycle(family, ts):
    from pydaq.pid_control import PIDControl

    engine = WebSessionEngine()
    engine.select_board(family)
    setup = dict(mode="simulation", ts=ts, type="PID", kp=1, ki=.25, kd=.01,
                 setpoint=20, disturbance=.15, unit="Pressure (kPa)", numerator="1",
                 denominator="s+0.2", calibration_equation_uv="2*x+5",
                 calibration_equation_vu="(x-5)/2")
    oracle = PIDControl(1, .25, .01, period=ts, setpoint=20, numerator="1",
                        denominator="s+0.2", unit=setup["unit"],
                        calibration_equation_uv=setup["calibration_equation_uv"],
                        calibration_equation_vu=setup["calibration_equation_vu"])
    oracle.simulate_system()
    oracle.disturbe = .15
    ack = engine.pid_live_start(setup)
    assert ack["ts"] == ts
    first = engine.pid_live_step(dict(steps=3))
    reference = [oracle.update_simulated_system() for _ in range(3)]
    engine.pid_live_update(dict(apply_at_cycle=3, setpoint=18, disturbance=.3))
    oracle.setpoint = 18
    oracle.disturbe = .3
    second = engine.pid_live_step(dict(steps=6))
    reference.extend(oracle.update_simulated_system() for _ in range(6))
    np.testing.assert_array_equal(first["time"] + second["time"], np.arange(9) * ts)
    np.testing.assert_array_equal(
        np.column_stack([first[key] + second[key] for key in ("output", "error", "setpoint", "control")]),
        reference,
    )


def test_pid_limits_bipolar_ni_output_without_changing_the_other_operations():
    engine = WebSessionEngine()
    engine.select_board("nidaq", device="Dev2")
    # The released PID NI task selects 0–5 V even on a bipolar device.
    bounds = engine.pid_live_start(dict(mode="hardware", type="P", kp=30, setpoint=10, ts=.05))
    assert (bounds["minimum"], bounds["maximum"]) == (0, 5)
    first = engine.pid_live_step(dict(steps=3))
    assert first["control"] == [5., 5., 5.]
    assert first["saturated"] == [True, True, True]
    engine.pid_live_update(dict(setpoint=-10))
    assert engine.pid_live_step(dict(steps=3))["control"] == [0., 0., 0.]
    # General NI signal generation still supports the bipolar device range.
    sent = engine.run_send_data(dict(output_channel="Dev2/ao0", waveform=[-10, 10], ts=.05))
    assert sent["applied"] == [-10, 10]
