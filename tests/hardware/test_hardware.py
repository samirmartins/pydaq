"""Require a connected board: pytest -m hardware.

PYDAQ_COM selects the Arduino port and PYDAQ_DEVICE the NI device.
Loopback wiring: Arduino D9 -> RC filter -> A0; NI-DAQ ao0 -> ai0.
"""

import os
import warnings

import numpy as np
import pytest
from nidaqmx.constants import TerminalConfiguration

from pydaq.data_acquisition import DataAcquisition
from pydaq.guis.realtime_plot import close_all_plot_windows
from pydaq.open_loop_experiment import OpenLoopExperiment
from pydaq.pid_control import PIDControl
from pydaq.signal_generation import SignalGeneration
from pydaq.utils.base import Base

pytestmark = pytest.mark.hardware

COM = os.environ.get("PYDAQ_COM", "COM1")
DEVICE = os.environ.get("PYDAQ_DEVICE", "Dev1")


@pytest.mark.parametrize("cls", [SignalGeneration, DataAcquisition, OpenLoopExperiment])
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


@pytest.mark.parametrize("cls", [SignalGeneration, DataAcquisition, OpenLoopExperiment])
def test_nidaq_info(cls):
    obj = cls()
    obj._nidaq_info()
    assert obj.device_names and obj.device_categories and obj.device_type


def _no_warnings(run):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        return run()


def _acquire(board, ts, duration, **options):
    data = DataAcquisition(ts=ts, session_duration=duration, plot_mode="no", save=False, **options)
    _no_warnings(getattr(data, f"data_acquisition_{board}"))
    return data.data[data.channels[0]], data.time_var[data.channels[0]]


def _step_to_5v(board, tmp_path, **channels):
    step = OpenLoopExperiment(step_time=0, step_max=5, ts=0.1, session_duration=2, **channels)
    step.path = str(tmp_path)
    getattr(step, f"open_loop_experiment_{board}")()
    return step.output[step.channels[0]][-1]


def test_arduino_loopback(tmp_path):
    out = _step_to_5v("arduino", tmp_path, com=COM, ao_channels=["D9"], ai_channels=["A0"])
    assert out == pytest.approx(5, abs=0.25)


def test_nidaq_loopback(tmp_path):
    out = _step_to_5v("nidaq", tmp_path, device=DEVICE, terminal="RSE")
    assert out == pytest.approx(5, abs=0.25)


def test_arduino_streams_at_1_khz_without_losses():
    values, times = _acquire("arduino", 0.001, 2, com=COM, channels=["A0"])
    assert len(values) == 2001
    assert times[0] == 0 and np.all(np.diff(times) > 0)
    assert times[-1] == pytest.approx(2, rel=0.01)
    assert np.ptp(np.diff(np.rint(np.array(times) * 1e6))) > 0


def test_arduino_falling_step(tmp_path):
    step = OpenLoopExperiment(
        com=COM,
        ao_channels=["D9"],
        ai_channels=["A0"],
        step_min=5,
        step_max=0,
        step_time=1,
        ts=0.02,
        session_duration=2,
        plot_mode="no",
        save=False,
    )
    step.open_loop_experiment_arduino()
    assert step.output["A0"][40] == pytest.approx(5, abs=0.25)
    assert step.output["A0"][-1] == pytest.approx(0, abs=0.25)


def test_arduino_step_lands_on_its_sample():
    """Even through a slow USB adapter. The RC filter may delay the first visible change by a few samples."""
    step = OpenLoopExperiment(
        com=COM,
        ao_channels=["D9"],
        ai_channels=["A0"],
        step_time=0.5,
        ts=0.001,
        session_duration=1,
        plot_mode="no",
        save=False,
    )
    _no_warnings(step.open_loop_experiment_arduino)
    first = int(np.argmax(np.array(step.output["A0"]) > 0.05))
    assert 501 <= first <= 510


def test_arduino_pid_reads_and_writes():
    pid = PIDControl(Kp=0.5, Ki=5, Kd=0, setpoint=2.5, period=0.05)
    pid.channels, pid.ao_channels, pid.com_port = ["A0"], ["D9"], COM
    assert pid.pid_control_arduino()
    try:
        _no_warnings(lambda: [pid.update_plot_arduino() for _ in range(200)])
        assert pid.feedback_value == pytest.approx(2.5, abs=0.25)
    finally:
        pid.ser.write(b"0\n")
        pid.ser.close()


def test_nidaq_acquires_at_10_khz():
    values, _ = _acquire("nidaq", 0.0001, 1, device=DEVICE, terminal="RSE", channels=["ai0"])
    assert len(values) == 10001


def test_nidaq_output_returns_to_zero(tmp_path):
    """Run with a USB-6008 and with a device whose outputs are hardware-timed."""
    _step_to_5v("nidaq", tmp_path, device=DEVICE, terminal="RSE")
    values, _ = _acquire("nidaq", 0.01, 0.5, device=DEVICE, terminal="RSE", channels=["ai0"])
    assert values[-1] == pytest.approx(0, abs=0.1)


def test_nidaq_sends_the_whole_signal(tmp_path):
    sender = SignalGeneration(
        data=np.full(200, 3.0), device=DEVICE, channels=["ao0"], ts=0.005, plot_mode="no"
    )
    sender.path = str(tmp_path)
    sender.signal_generation_nidaq()
    assert len(sender.sent_data_history["ao0"]) == 200
    np.testing.assert_array_equal(np.loadtxt(sender.saved_time_file), sender.time_var["ao0"])
