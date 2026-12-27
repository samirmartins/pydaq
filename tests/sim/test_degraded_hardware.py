"""Hardware that is slow or fails halfway: PyDAQ warns and releases ports and tasks."""

import threading
import warnings

import fakes
import numpy as np
import pytest
from fakes import Plant

from pydaq.data_acquisition import DataAcquisition
from pydaq.lqr_control import LQRControl
from pydaq.open_loop_experiment import OpenLoopExperiment
from pydaq.signal_generation import SignalGeneration
from pydaq.system_identification import SystemIdentification

KINDS = ["get", "send", "step", "lqr"]
BOARDS = ["arduino", "nidaq"]
# The call each worker thread makes on every sample.
EXCHANGE = {
    "arduino": dict(get="read", send="write", step="read", lqr="read"),
    "nidaq": dict(get="read", send="write", step="read", lqr="read"),
}


@pytest.fixture
def experiment(tmp_path, arduino, nidaq, clock):
    """Build a short experiment and return it with its runner and a sample counter."""

    def make(kind, board, plot_mode="no"):
        ai, ao, pin = ("A0", "D9", 9) if board == "arduino" else ("ai0", "ao0", 0)
        arduino.plant = nidaq.plant = Plant(0.9, 0.5, inputs=(pin,))
        timing = dict(ts=0.1, session_duration=0.4, plot_mode=plot_mode)
        if kind == "get":
            device = "Arduino" if board == "arduino" else "Dev1"
            obj = DataAcquisition(device=device, channels=[ai], **timing)
            run, count = f"data_acquisition_{board}", lambda: len(obj.data[ai])
        elif kind == "send":
            obj = SignalGeneration(data=[5, 4, 5, 4, 5], channels=[ao], ts=0.1, plot_mode=plot_mode)
            run, count = f"signal_generation_{board}", lambda: len(obj.sent_data_history[ao])
        elif kind == "step":
            obj = OpenLoopExperiment(
                ai_channels=[ai], ao_channels=[ao], step_time=0, step_min=3, **timing
            )
            run, count = f"open_loop_experiment_{board}", lambda: len(obj.output[ai])
        else:
            obj = LQRControl(**timing)
            obj.channels, obj.ao_channels = [ai], [ao]
            obj.A, obj.B, obj.Q, obj.R = (np.eye(1) * v for v in (0.9, 0.5, 1, 1))
            obj.use_reference, obj.x_ref, obj.u_eq = True, [2.0], [0.4]
            run, count = f"lqr_control_{board}", lambda: len(obj.time_var)
        obj.path = str(tmp_path)
        return obj, getattr(obj, run), count

    return make


def intercept(monkeypatch, board, kind, arduino, before):
    """Run `before(*args)` ahead of every sample exchanged by the acquisition thread."""
    name = EXCHANGE[board][kind]
    target = arduino if board == "arduino" else fakes.FakeTask
    real = getattr(target, name)

    def call(*args, **kwargs):
        if threading.current_thread() is not threading.main_thread():
            before(*args)
        return real(*args, **kwargs)

    monkeypatch.setattr(target, name, call)


@pytest.mark.parametrize("plot_mode", ["no", "realtime"])
@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize("kind", KINDS)
def test_slow_hardware_is_reported(
    experiment, monkeypatch, arduino, nidaq, clock, kind, board, plot_mode
):
    obj, run, count = experiment(kind, board, plot_mode)
    if kind == "send":
        nidaq.ao_hw_timed = False  # otherwise the only write happens before the signal starts

    def stall(*args):
        clock.now += 1.0  # ten sample periods
        fakes._real_sleep(0.02)  # leaves the consumer waiting on an empty queue

    intercept(monkeypatch, board, kind, arduino, stall)
    with pytest.warns(UserWarning, match="Host"):
        run()
    assert count() == 5
    if board == "nidaq" and kind != "send":
        assert obj.ni_timing.host_overruns == 5
        if kind != "lqr":
            np.testing.assert_allclose(obj.time_var["ai0"], np.arange(5) / 10)


@pytest.mark.parametrize("kind", ["send", "step", "lqr"])
def test_failed_shutdown_releases_the_port(experiment, monkeypatch, arduino, kind):
    real = arduino.write

    def write(message):
        if message.decode().strip().endswith(":0"):
            raise OSError("unplugged")
        real(message)

    monkeypatch.setattr(arduino, "write", write)
    obj, run, count = experiment(kind, "arduino")
    run()
    assert count() == 5 and not arduino.is_open


@pytest.mark.parametrize("kind", ["send", "step", "lqr"])
def test_failed_shutdown_closes_the_tasks(experiment, monkeypatch, nidaq, kind):
    real = fakes.FakeTask.write

    def write(task, value, **kwargs):
        if type(value) is int and value == 0:  # only the shutdown writes the literal 0
            raise OSError("unplugged")
        return real(task, value, **kwargs)

    monkeypatch.setattr(fakes.FakeTask, "write", write)
    obj, run, count = experiment(kind, "nidaq")
    run()
    assert count() == 5 and nidaq.closed == len(nidaq.tasks)


@pytest.fixture
def unplugged(monkeypatch):
    """Every NI-DAQ exchange fails; exceptions that escape worker threads are collected."""

    def fail(*args, **kwargs):
        raise OSError("device unplugged")

    crashes = []
    monkeypatch.setattr(fakes.FakeTask, "read", fail)
    monkeypatch.setattr(fakes.FakeTask, "write", fail)
    monkeypatch.setattr(threading, "excepthook", lambda args: crashes.append(args.exc_type))
    return crashes


@pytest.mark.parametrize("kind", KINDS)
def test_driver_error_closes_the_tasks(experiment, unplugged, nidaq, kind):
    obj, run, count = experiment(kind, "nidaq")
    run()
    assert count() == 0 and nidaq.closed == len(nidaq.tasks) > 0


@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize("kind", KINDS)
def test_driver_error_reaches_the_caller(experiment, unplugged, arduino, tmp_path, kind, board):
    previous = {
        name: tmp_path / name for name in ("time.dat", "data.dat", "input.dat", "output.dat")
    }
    for path in previous.values():
        path.write_text("1.0")
    arduino.fail_open = True
    obj, run, count = experiment(kind, board)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        run()
    assert any("PYDAQ" in str(w.message) for w in caught), f"only the thread saw {unplugged}"
    assert all(path.read_text() == "1.0" for path in previous.values())  # last data is kept (B34)


@pytest.mark.parametrize("kind, fail_on", [("get", 1), ("send", 1), ("step", 2), ("lqr", 2)])
def test_nidaq_task_creation_failure_does_not_hang_or_leak(
    experiment, monkeypatch, nidaq, kind, fail_on
):
    """Failing Task() creation must not deadlock, leak tasks, or raise UnboundLocalError (B45)."""
    import nidaqmx

    calls = 0
    real_task = nidaqmx.Task
    crashes = []

    def flaky_task():
        nonlocal calls
        calls += 1
        if calls == fail_on:
            raise OSError("failed to create task")
        return real_task()

    monkeypatch.setattr(nidaqmx, "Task", flaky_task)
    monkeypatch.setattr(threading, "excepthook", lambda args: crashes.append(args.exc_type))
    obj, run, count = experiment(kind, "nidaq")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        run()
    assert not crashes
    assert nidaq.closed == len(nidaq.tasks)
    assert any("PYDAQ" in str(w.message) for w in caught)


def test_nidaq_shutdown_writes_clamped_safe_value(tmp_path, nidaq, clock):
    """NI-DAQ shutdown must write a value inside [min_val, max_val], not hardcoded 0 (B46)."""
    sender = SignalGeneration(
        data=[2.0, 3.0], channels=["ao0"], ao_min=1.0, ao_max=5.0, ts=0.1, plot_mode="no"
    )
    sender.path = str(tmp_path)
    sender.signal_generation_nidaq()
    assert nidaq.written[-1] == pytest.approx(1.0)

    nidaq.written.clear()
    step = OpenLoopExperiment(
        ai_channels=["ai0"],
        ao_channels=["ao0"],
        step_min=1.0,
        step_max=4.0,
        step_time=0.0,
        ts=0.1,
        session_duration=0.2,
        plot_mode="no",
    )
    step.path = str(tmp_path)
    step.open_loop_experiment_nidaq()
    assert nidaq.written[-1] == pytest.approx(1.0)

    for ao_min, safe in ((-5.0, 0.0), (1.0, 1.0)):
        model = SystemIdentification(
            ao_min=ao_min, ao_max=5.0, ts=0.1, session_duration=0, save=False, plot_mode="no"
        )
        model.system_identification_nidaq()
        assert nidaq.written[-1] == pytest.approx(safe)


def output_experiment(kind, **limits):
    common = dict(ts=0.1, plot_mode="no")
    if kind == "send":
        return SignalGeneration(
            data=[[2.0, 3.0]] * 3, channels=["ao0", "ao1"], **common
        ).signal_generation_nidaq
    if kind == "step":
        return OpenLoopExperiment(
            ao_channels=["ao0", "ao1"], step_time=0.1, session_duration=0.4, save=False, **common
        ).open_loop_experiment_nidaq
    model = SystemIdentification(
        ao_min=-1,
        session_duration=3,
        start_save_time=0,
        save=False,
        degree=1,
        out_lag=1,
        inp_lag=1,
        **common,
    )
    return model.system_identification_nidaq


@pytest.mark.parametrize("hw_timed", [True, False])
@pytest.mark.parametrize("kind", ["send", "step", "model"])
def test_nidaq_outputs_return_to_zero(nidaq, clock, kind, hw_timed):
    """A buffered task refuses a single sample, so the output would stay on after the experiment."""
    nidaq.plant, nidaq.ao_hw_timed = Plant(0.9, 0.5, inputs=(0,)), hw_timed
    output_experiment(kind)()
    assert nidaq.ao_now and set(nidaq.ao_now.values()) == {0.0}
    assert nidaq.closed == len(nidaq.tasks)


@pytest.mark.parametrize("kind", ["send", "step", "model"])
def test_failure_to_return_to_zero_is_reported(nidaq, clock, monkeypatch, kind):
    nidaq.plant = Plant(0.9, 0.5, inputs=(0,))
    real = fakes.FakeTask.write

    def write(task, value, **kwargs):
        if not np.any(value):
            raise OSError("unplugged")
        return real(task, value, **kwargs)

    monkeypatch.setattr(fakes.FakeTask, "write", write)
    with pytest.warns(UserWarning, match="may still be on.*unplugged"):
        output_experiment(kind)()
    assert nidaq.closed == len(nidaq.tasks)


def test_fake_arduino_follows_the_firmware_commands(arduino):
    arduino.write(b"9:100,10:50\n")
    arduino.write(b"W,9,0\n")  # pairs without ':' are ignored
    assert arduino.duty == {9: 100, 10: 50}
    arduino.write(b"W,9:0\n")
    assert arduino.duty == {9: 0, 10: 50}
    arduino.write(b"0\n")  # the only command that clears every pin
    assert arduino.duty == {}


def test_unexpected_worker_error_is_reported(arduino, clock):
    """A channel the board does not have must not fail in silence."""
    from pydaq.data_acquisition import DataAcquisition

    data = DataAcquisition(ts=0.1, session_duration=1, plot_mode="no", save=False)
    data.channels = ["A9"]
    with pytest.warns(UserWarning, match="UNO has A0 to A5; A9 is not available"):
        assert data.data_acquisition_arduino() is False


@pytest.mark.parametrize("kind", ["step", "model"])
def test_failed_trigger_is_reported(nidaq, clock, monkeypatch, kind):
    """Report an unexpected I/O error during trigger setup."""

    def fail(*args, **kwargs):
        raise OSError("trigger not supported")

    nidaq.plant = Plant(0.9, 0.5, inputs=(0,))
    monkeypatch.setattr(fakes._FakeStartTrigger, "cfg_dig_edge_start_trig", fail)
    with pytest.warns(UserWarning, match="NI-DAQ communication failed.*trigger not supported"):
        output_experiment(kind)()
    assert nidaq.written == (
        [[0, 0]] if kind == "step" else [0]
    )  # Only the safety write during cleanup.
