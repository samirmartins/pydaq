"""Hardware-timed acquisition: the time of a sample comes from the board, not from how many arrived."""

import warnings

import numpy as np
import pytest

import fakes
from pydaq.get_data import GetData
from pydaq.get_model import GetModel
from pydaq.step_response import StepResponse


def experiment(kind, board, ts=0.1, duration=5.0):
    ai, ao = (["A0"], ["D9"]) if board == "arduino" else (["ai0"], ["ao0"])
    common = dict(ts=ts, session_duration=duration, plot_mode="no", save=False)
    if kind == "get":
        obj = GetData(channels=ai, **common)
        run, times = getattr(obj, f"get_data_{board}"), lambda: obj.time_var[ai[0]]
    elif kind == "step":
        obj = StepResponse(ai_channels=ai, ao_channels=ao, step_time=duration / 2, **common)
        run, times = getattr(obj, f"step_response_{board}"), lambda: obj.time_var[ai[0]]
    else:
        obj = GetModel(ai_channels=ai, ao_channels=ao, start_save_time=0, degree=1, out_lag=1, inp_lag=1, **common)
        run, times = getattr(obj, f"get_model_{board}"), lambda: obj.time_var
    obj.com_port = "COM1"
    return obj, run, times


@pytest.mark.parametrize("kind", ["get", "step", "model"])
def test_lost_frames_do_not_shift_time(arduino, clock, kind):
    arduino.plant, arduino.lost = fakes.first_order(), range(10, 15)
    obj, run, times = experiment(kind, "arduino")
    with pytest.warns(UserWarning, match="5 Arduino frame.s. dropped"):
        run()
    np.testing.assert_allclose(times(), np.delete(np.arange(51), range(10, 15)) * 0.1, atol=1e-9)


@pytest.mark.parametrize("kind", ["get", "step", "model"])
def test_losing_the_last_frames_ends_the_experiment(arduino, clock, kind):
    arduino.plant, arduino.lost = fakes.first_order(), range(49, 60)
    obj, run, times = experiment(kind, "arduino")
    with pytest.warns(UserWarning, match="dropped"):
        run()
    assert times()[-1] == pytest.approx(4.8)


def test_input_holds_what_the_board_received_when_frames_are_lost(arduino, clock):
    """The step is sent after the lost frames, so the samples before it still belong to the old input."""
    arduino.plant, arduino.lost = fakes.first_order(a=0), range(20, 30)  # the step is due at sample 25
    obj, run, _ = experiment("step", "arduino")
    with pytest.warns(UserWarning, match="dropped"):
        run()
    applied, measured = np.array(obj.input["A0"][:-1]), np.array(obj.output["A0"][1:])
    np.testing.assert_allclose(applied, measured, atol=0.01)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("kind", ["get", "step", "model"])
def test_transport_delay_is_not_a_timing_error(arduino, nidaq, clock, monkeypatch, kind, board):
    """USB delivers the samples about 16 ms later, but the board timed them correctly."""
    arduino.plant = nidaq.plant = fakes.first_order(pin=9 if board == "arduino" else 0)
    obj, run, _ = experiment(kind, board, ts=0.001, duration=0.2)
    target = arduino if board == "arduino" else fakes.FakeTask
    real, state = target.read, dict(samples=0, start=None)

    def read(*args, **kwargs):
        """Block until the samples asked for exist and cross the USB cable."""
        data = real(*args, **kwargs)
        if state["start"] is None:
            state["start"] = clock.now
        state["samples"] += len(data) // 8 if board == "arduino" else len(data)
        clock.now = max(clock.now, state["start"] + state["samples"] * obj.ts + 0.016)
        return data

    monkeypatch.setattr(target, "read", read)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        run()
    assert state["samples"] == 201 and not [w for w in caught if "CANNOT trust" in str(w.message)]
