"""The released tuner requires a real, isolated positive step with valid measurements."""
import numpy as np
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("case,notice", [
    ("returned-input", "single input transition"),
    ("nonincreasing-clock", "valid sample times"),
    ("nonfinite-output", "finite samples"),
    ("insufficient", "at least three"),
    ("down-step", "no positive step response"),
    ("negative-gain", "no positive step response"),
    ("saturated", "no positive step response"),
])
def test_tuning_refuses_invalid_or_unsupported_step_records(case, notice):
    time = np.arange(0, 4, .05)
    input_signal = 4 * (time >= 1).astype(float)
    output = 2 * (1 - np.exp(-np.maximum(0, time - 1.2) / .5))
    if case == "returned-input":
        input_signal[time >= 2.5] = 0
    elif case == "nonincreasing-clock":
        time[27] = time[26]
    elif case == "nonfinite-output":
        output[27] = np.nan
    elif case == "insufficient":
        time, input_signal, output = map(np.asarray, ([0., .05], [0., 4.], [0., .25]))
    elif case == "down-step":
        input_signal, output = 4 - input_signal, 2 - output
    elif case == "negative-gain":
        output = 2 - output
    elif case == "saturated":
        output[:] = 5
    actual = WebSessionEngine().tune_recorded_step(dict(
        time=time, input=input_signal, output=output, controller_type="PID",
    ))
    assert (actual["Kp"], actual["Ki"], actual["Kd"]) == (0, 0, 0)
    assert not actual["tangent_t"]
    assert notice in " ".join(actual["warnings"])
