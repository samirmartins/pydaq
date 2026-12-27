"""Closing the plot window must end a session at once, in real time, whatever the sampling period."""

import time

import numpy as np
import pytest

from pydaq.data_acquisition import DataAcquisition
from pydaq.lqr_control import LQRControl
from pydaq.open_loop_experiment import OpenLoopExperiment
from pydaq.signal_generation import SignalGeneration
from pydaq.system_identification import SystemIdentification

TS = 4.0


def build(module):
    common = dict(ts=TS, session_duration=10 * TS, plot_mode="realtime", save=False)
    if module == "signal_generation":
        return SignalGeneration(data=np.ones(10), ts=TS, plot_mode="realtime")
    if module == "lqr_control":
        obj, one = LQRControl(**common), np.eye(1)
        obj.A, obj.B, obj.C, obj.D, obj.Q, obj.R = one * 0.8, one * 0.2, one, one * 0, one, one
        return obj
    return {
        "data_acquisition": DataAcquisition,
        "open_loop_experiment": OpenLoopExperiment,
        "system_identification": SystemIdentification,
    }[module](**common)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize(
    "module",
    [
        "data_acquisition",
        "signal_generation",
        "open_loop_experiment",
        "system_identification",
        "lqr_control",
    ],
)
def test_closing_the_plot_does_not_wait_for_the_sampling_period(
    module, board, arduino, nidaq, monkeypatch
):
    obj = build(module)
    inputs, outputs = (["A0"], ["D9"]) if board == "arduino" else (["ai0"], ["ao0"])
    obj.channels = outputs if module == "signal_generation" else inputs
    obj.ao_channels, obj.com_port, obj.device = outputs, "COM1", "Dev1"
    closed = []

    def close(*args, **kwargs):
        closed.append(time.monotonic())
        obj._on_plot_close(None)

    monkeypatch.setattr(
        obj, "_update_plot_lqr" if module == "lqr_control" else "_update_plot", close
    )
    getattr(obj, f"{module}_{board}")()
    # Must stop well before the next TS = 4.0 s sample, allowing for slow CI runners.
    assert time.monotonic() - closed[0] < 1.5
