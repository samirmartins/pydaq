"""Require a connected board: pytest -m hardware.

PYDAQ_COM selects the Arduino port and PYDAQ_DEVICE the NI device.
Loopback wiring: Arduino D9 -> RC filter -> A0; NI-DAQ ao0 -> ai0.
"""

import os

import pytest
from nidaqmx.constants import TerminalConfiguration

from pydaq.get_data import GetData
from pydaq.guis.realtime_plot import close_all_plot_windows
from pydaq.send_data import SendData
from pydaq.step_response import StepResponse
from pydaq.utils.base import Base

pytestmark = pytest.mark.hardware

COM = os.environ.get("PYDAQ_COM", "COM1")
DEVICE = os.environ.get("PYDAQ_DEVICE", "Dev1")


@pytest.mark.parametrize("cls", [SendData, GetData, StepResponse])
def test_constructor_and_plot(cls, tmp_path):
    obj = cls()
    assert obj.device == "Dev1" and obj.com_port == "COM1"
    obj._start_updatable_plot()
    assert obj.fig._label == "iter_plot"
    obj.path = str(tmp_path)
    obj._save_data([1, 2, 3], "test.dat")
    assert (tmp_path / "test.dat").is_file()
    close_all_plot_windows()


def test_terminal_map():
    assert Base().term_map["Diff"] == TerminalConfiguration.DIFF


@pytest.mark.parametrize("cls", [SendData, GetData, StepResponse])
def test_nidaq_info(cls):
    obj = cls()
    obj._nidaq_info()
    assert obj.device_names and obj.device_categories and obj.device_type


def _step_to_5v(board, tmp_path, **channels):
    step = StepResponse(step_time=0, step_max=5, ts=0.1, session_duration=2, **channels)
    step.path = str(tmp_path)
    getattr(step, f"step_response_{board}")()
    return step.output[step.channels[0]][-1]


def test_arduino_loopback(tmp_path):
    out = _step_to_5v("arduino", tmp_path, com=COM, ao_channels=["D9"], ai_channels=["A0"])
    assert out == pytest.approx(5, abs=0.25)


def test_nidaq_loopback(tmp_path):
    out = _step_to_5v("nidaq", tmp_path, device=DEVICE, terminal="RSE")
    assert out == pytest.approx(5, abs=0.25)
