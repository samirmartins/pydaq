"""Closing the plot window must end a session at once, in real time, whatever the sampling period."""

import time

import numpy as np
import pytest

from pydaq.get_data import GetData
from pydaq.get_model import GetModel
from pydaq.lqr_control import LQRControl
from pydaq.send_data import SendData
from pydaq.step_response import StepResponse

TS = 4.0


def build(module):
    common = dict(ts=TS, session_duration=10 * TS, plot_mode="realtime", save=False)
    if module == "send_data":
        return SendData(data=np.ones(10), ts=TS, plot_mode="realtime")
    if module == "lqr_control":
        obj, one = LQRControl(**common), np.eye(1)
        obj.A, obj.B, obj.C, obj.D, obj.Q, obj.R = one * 0.8, one * 0.2, one, one * 0, one, one
        return obj
    return {"get_data": GetData, "step_response": StepResponse, "get_model": GetModel}[module](**common)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("module", ["get_data", "send_data", "step_response", "get_model", "lqr_control"])
def test_closing_the_plot_does_not_wait_for_the_sampling_period(module, board, arduino, nidaq, monkeypatch):
    obj = build(module)
    inputs, outputs = (["A0"], ["D9"]) if board == "arduino" else (["ai0"], ["ao0"])
    obj.channels = outputs if module == "send_data" else inputs
    obj.ao_channels, obj.com_port, obj.device = outputs, "COM1", "Dev1"
    closed = []

    def close(*args, **kwargs):
        closed.append(time.monotonic())
        obj._on_plot_close(None)

    monkeypatch.setattr(obj, "_update_plot_lqr" if module == "lqr_control" else "_update_plot", close)
    getattr(obj, f"{module}_{board}")()
    assert time.monotonic() - closed[0] < 0.3
