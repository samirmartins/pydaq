"""PID and data-driven controllers share the same hardware loop API: run both."""

import threading
import time

import fakes
import pytest
from fakes import first_order

from pydaq.data_driven_control import (
    DataDrivenControl,
    DataDrivenController,
    create_default_ncbt_basis,
)
from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog
from pydaq.pid_control import PIDControl

RHO = [0.5, -0.35]
BETA = create_default_ncbt_basis(2)


def pid(setpoint):
    return PIDControl(0.5, 0.3, 0, setpoint=setpoint, period=1)


def ddc(setpoint):
    return DataDrivenControl(rho=RHO, beta=BETA, setpoint=setpoint, period=1)


@pytest.fixture(params=["pid", "ddc"])
def kind(request):
    return request.param


@pytest.fixture
def loop(kind, arduino, nidaq, clock):
    """Return (controller, one_step) for a board, already initialised."""

    def make(board, setpoint=2.0):
        control = (pid if kind == "pid" else ddc)(setpoint)
        if board == "arduino":
            arduino.plant = first_order(pin=9, ch=0)
            control.channels, control.ao_channels = ["A0"], ["D9"]
        else:
            nidaq.plant = first_order(pin=0, ch=0)
            control.channels, control.ao_channels = ["ai0"], ["ao0"]
        getattr(control, f"{'pid' if kind == 'pid' else 'data_driven'}_control_{board}")()
        return control, getattr(control, f"update_plot_{board}")

    return make


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_loop_reaches_setpoint(loop, board):
    control, step = loop(board)
    for _ in range(100):
        feedback, error, setpoint, action = step()
    assert feedback == pytest.approx(2, abs=0.05) and error == pytest.approx(0, abs=0.05)
    assert setpoint == 2 and 0 <= action <= 5


@pytest.mark.parametrize("setpoint, volts, duty", [(100, 5, 255), (-100, 0, 0)])
def test_arduino_saturation(loop, arduino, setpoint, volts, duty):
    _, step = loop("arduino", setpoint)
    assert step()[3] == volts and arduino.sent[-1].removeprefix("W:") == f"9:{duty}"


@pytest.mark.parametrize("setpoint, volts", [(100, 5), (-100, 0)])
def test_nidaq_saturation(loop, nidaq, setpoint, volts):
    _, step = loop("nidaq", setpoint)
    assert step()[3] == volts and nidaq.written == [volts]


@pytest.mark.parametrize("frame", [b"1,2\r\n", b"garbage\r\n"])
def test_bad_frame_keeps_last_reading(loop, arduino, frame):
    control, step = loop("arduino")
    for _ in range(5):
        step()
    last = control.feedback_value
    arduino.frame = frame
    assert step()[0] == last


def test_wrong_firmware(loop, arduino):
    arduino.frame = b"hello\n"
    with pytest.warns(UserWarning, match="Firmware not detected.*Tools > Hardware Setup"):
        control, _ = loop("arduino")
    assert control.control_running is False and not arduino.is_open


def test_nidaq_without_driver(loop, no_nidaq, errors):
    control, step = loop("nidaq")
    assert errors and step() == (0.0, 0.0, 2.0, 0.0)


def test_ddc_action_matches_the_controller(arduino, clock):
    arduino.plant = first_order(pin=9, ch=0)
    control = ddc(2.0)
    control.channels, control.ao_channels = ["A0"], ["D9"]
    control.data_driven_control_arduino()
    reference = DataDrivenController(RHO, BETA)
    for _ in range(20):
        feedback, error, _, action = control.update_plot_arduino()
        assert action == pytest.approx(min(max(reference.update(2 - feedback), 0), 5))
    control.data_driven_control_arduino()
    assert control.controller.update(1.0) == pytest.approx(sum(RHO[:1]))


def test_nidaq_maps_default_string_terminal_config(nidaq):
    """PIDControl and DataDrivenControl must map default string terminal 'Diff' via term_map (B57)."""
    from pydaq.utils.base import TerminalConfiguration

    pid = PIDControl(Kp=1.0, Ki=0.0, Kd=0.0, setpoint=1.0)
    pid.channels, pid.ao_channels = ["ai0"], ["ao0"]
    pid.pid_control_nidaq()
    assert nidaq.tasks[-2].ai_channels.config["terminal_config"] == TerminalConfiguration.DIFF

    dc = ddc(1.0)
    dc.channels, dc.ao_channels = ["ai0"], ["ao0"]
    dc.data_driven_control_nidaq()
    assert nidaq.tasks[-2].ai_channels.config["terminal_config"] == TerminalConfiguration.DIFF


@pytest.mark.parametrize("problem", ["Firmware", "port busy", "NI-DAQmx"])
def test_failed_start_stops_the_pid_dialog(
    qtbot, arduino, nidaq, no_nidaq, errors, tmp_path, problem
):
    """The dialog must report the failure, not run the loop and not save fake samples (B60)."""
    arduino.frame = b"wrong\n" if problem == "Firmware" else None
    arduino.fail_open = problem == "port busy"
    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    if problem == "NI-DAQmx":
        dialog.check_board("nidaq", "Dev1", ["ao0"], ["ai0"], "Diff", False)
    else:
        dialog.check_board("arduino", "COM1", ["D9"], ["A0"], None, False)
    dialog.set_parameters(1, 0, 0, 0, "1", "s+1", 2.0, "V", "", "", 0.01, str(tmp_path), True)
    assert len(errors) == 1 and problem in errors[0]
    assert not dialog.control_running and not dialog.pushButton_startstop.isEnabled()
    dialog.go_back()
    assert not list(tmp_path.glob("*.dat"))


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_board_unplugged_during_the_pid_dialog(qtbot, monkeypatch, arduino, nidaq, errors, board):
    """The loop stops, the output is turned off, the user is told and nothing stays open (B34, B45)."""
    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    ids = (
        ("COM1", ["D9"], ["A0"], None) if board == "arduino" else ("Dev1", ["ao0"], ["ai0"], "Diff")
    )
    dialog.check_board(board, *ids, False)
    dialog.set_parameters(1, 0, 0, 0, "1", "s+1", 2.0, "V", "", "", 0.01, "", False)
    qtbot.waitUntil(lambda: dialog.buffer.count > 2)

    def fail(*args, **kwargs):
        raise OSError("device unplugged")

    if board == "arduino":
        monkeypatch.setattr(arduino, "write", fail)
    else:
        monkeypatch.setattr(fakes.FakeTask, "read", fail)
    qtbot.waitUntil(lambda: bool(errors))
    assert "device unplugged" in errors[0] and not dialog.control_running
    assert not dialog.pushButton_startstop.isEnabled()
    assert not arduino.is_open and nidaq.closed == len(nidaq.tasks)
    assert board == "arduino" or nidaq.written[-1] == 0
    dialog.go_back()
    assert len(errors) == 1


def test_pid_nidaq_closes_the_tasks_when_a_channel_fails(monkeypatch, nidaq):
    def fail(*args, **kwargs):
        raise OSError("invalid channel")

    monkeypatch.setattr(fakes._Channels, "add_ao_voltage_chan", fail)
    with pytest.raises(OSError, match="invalid channel"):
        pid(2.0).pid_control_nidaq()
    assert nidaq.closed == len(nidaq.tasks) == 2


def test_failed_firmware_returns_false_and_guards_update_plot_arduino(arduino, clock):
    """Failed firmware check must return False and update_plot_arduino must not write to a closed port (B60)."""
    arduino.frame = b"wrong\n"

    pid = PIDControl(Kp=1.0, Ki=0.0, Kd=0.0, setpoint=2.0)
    pid.channels, pid.ao_channels = ["A0"], ["D9"]
    with pytest.warns(UserWarning, match="Firmware"):
        ok_pid = pid.pid_control_arduino()
    assert ok_pid is False
    assert pid.update_plot_arduino() == (0.0, 0.0, 2.0, 0.0)

    dc = ddc(2.0)
    dc.channels, dc.ao_channels = ["A0"], ["D9"]
    with pytest.warns(UserWarning, match="Firmware"):
        ok_ddc = dc.data_driven_control_arduino()
    assert ok_ddc is False
    assert dc.update_plot_arduino() == (0.0, 0.0, 2.0, 0.0)


@pytest.fixture
def slow_pid(qtbot, arduino, monkeypatch):
    """Dialog already running on an Arduino with a 4 s sampling period."""
    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    dialog.check_board("arduino", "COM1", ["D9"], ["A0"], None, False)
    # Wait for the worker directly, without dispatching unrelated Qt paint events.
    first_sample = threading.Event()
    append = dialog.buffer.append_sample

    def record(*args, **kwargs):
        append(*args, **kwargs)
        first_sample.set()

    monkeypatch.setattr(dialog.buffer, "append_sample", record)
    dialog.set_parameters(1, 0, 0, 0, "1", "s+1", 2.0, "V", "", "", 4.0, "", False)
    try:
        assert first_sample.wait(5) and dialog.buffer.count == 1
        yield dialog
    finally:
        dialog.go_back()


@pytest.mark.parametrize("action", ["go_back", "stopstart"])
def test_pid_stops_without_waiting_for_the_sampling_period(slow_pid, action):
    start = time.monotonic()
    getattr(slow_pid, action)()
    slow_pid.control_thread.join(timeout=0.3)
    assert not slow_pid.control_thread.is_alive() and time.monotonic() - start < 0.3
    slow_pid.go_back()


def test_pid_releases_the_board_only_after_the_loop_ends(slow_pid, monkeypatch):
    """A board that takes more than 2 s to answer must not lose its port in the middle of the reading."""
    slow_pid.stopstart()
    slow_pid.control_thread.join()
    reading = threading.Event()

    def slow_reading():
        reading.set()
        time.sleep(2.3)
        return 0.0, 0.0, 0.0, 0.0

    monkeypatch.setattr(slow_pid.pid, "update_plot_arduino", slow_reading)
    running = []
    release = slow_pid._release_hardware
    monkeypatch.setattr(
        slow_pid,
        "_release_hardware",
        lambda: (running.append(slow_pid.control_thread.is_alive()), release()),
    )
    slow_pid.stopstart()
    assert reading.wait(1)
    slow_pid.go_back()
    assert running == [False]


def test_pause_waits_for_inflight_cycle(slow_pid, monkeypatch):
    dialog = slow_pid
    dialog.stopstart()
    dialog.control_thread.join()
    entered, finish = threading.Event(), threading.Event()
    read = dialog.pid.update_plot_arduino

    def wait_for_pause():
        entered.set()
        assert finish.wait(2)
        return read()

    monkeypatch.setattr(dialog.pid, "update_plot_arduino", wait_for_pause)
    for _ in range(100):
        entered.clear()
        finish.clear()
        elapsed = dialog.elapsed_time
        dialog.stopstart()
        assert entered.wait(1)
        dialog.stopstart()
        snapshot = dialog.elapsed_time
        finish.set()
        dialog.control_thread.join(1)
        assert snapshot == elapsed < dialog.elapsed_time
    dialog.go_back()
    times, _ = dialog.buffer.to_lists()
    assert len(times) == 101 and all(a < b for a, b in zip(times, times[1:]))


def test_pid_distinguishes_stale_feedback_from_measurements(arduino, clock):
    control = pid(1)
    control.channels, control.ao_channels = ["A0"], ["D9"]
    control.pid_control_arduino()
    arduino.jitter = {2: 36}
    control.update_plot_arduino()
    assert control.measurement_time == 0
    arduino.frame = b""
    with pytest.warns(UserWarning, match="Invalid frame"):
        control.update_plot_arduino()
    assert control.measurement_time is None
    arduino.frame = None
    control.update_plot_arduino()
    assert control.measurement_time == 0.002036


def test_periodic_ni_feedback_preserves_control_law(loop, monkeypatch):
    """The new clock must not change saturation, tracking or controller history."""
    import numpy as np
    from nidaqmx.constants import AcquisitionType

    def response():
        controller, step = loop("nidaq")
        rows = []
        for k in range(120):
            controller.setpoint = 20.0 if k < 5 else 2.0
            rows.append((*step(), getattr(controller, "integral", 0.0)))
        return controller, np.array(rows)

    host, reference = response()
    assert host.ni_timing.strategy == "C"
    original = fakes.FakeTask.read

    def read(task):
        task._read_pos += 1
        return original(task)

    monkeypatch.setattr(fakes.FakeTask, "read", read)
    monkeypatch.setattr(fakes.FakeTask, "avail_samp_per_chan", 0, raising=False)
    monkeypatch.setattr(
        fakes.FakeDevice, "ai_samp_modes", [AcquisitionType.CONTINUOUS], raising=False
    )
    periodic, result = response()
    assert periodic.ni_timing.strategy == "B"
    np.testing.assert_allclose(result, reference, rtol=1e-12, atol=1e-12)
