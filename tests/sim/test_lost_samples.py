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
