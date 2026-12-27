"""Hardware-timed acquisition: the time of a sample comes from the board, not from how many arrived."""

import json
import warnings

import fakes
import numpy as np
import pytest

from pydaq.data_acquisition import DataAcquisition
from pydaq.open_loop_experiment import OpenLoopExperiment
from pydaq.system_identification import SystemIdentification


def experiment(kind, board, ts=0.1, duration=5.0):
    ai, ao = (["A0"], ["D9"]) if board == "arduino" else (["ai0"], ["ao0"])
    common = dict(ts=ts, session_duration=duration, plot_mode="no", save=False)
    if kind == "get":
        obj = DataAcquisition(channels=ai, **common)
        run, times = getattr(obj, f"data_acquisition_{board}"), lambda: obj.time_var[ai[0]]
    elif kind == "step":
        obj = OpenLoopExperiment(ai_channels=ai, ao_channels=ao, step_time=duration / 2, **common)
        run, times = getattr(obj, f"open_loop_experiment_{board}"), lambda: obj.time_var[ai[0]]
    else:
        obj = SystemIdentification(
            ai_channels=ai,
            ao_channels=ao,
            start_save_time=0,
            degree=1,
            out_lag=1,
            inp_lag=1,
            **common,
        )
        run, times = getattr(obj, f"system_identification_{board}"), lambda: obj.time_var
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


@pytest.mark.parametrize("kind", ["get", "step", "model"])
def test_time_follows_the_period_the_board_runs(arduino, clock, monkeypatch, kind):
    """The board counts whole microseconds, so the saved time uses its period, not the typed ts."""
    follow_input(arduino, monkeypatch)
    obj, run, times = experiment(kind, "arduino", ts=0.00523456, duration=0.1)
    run()
    assert "S:5235,1" in arduino.sent
    np.testing.assert_allclose(times(), np.arange(len(times())) * 0.005235, rtol=0, atol=1e-12)


@pytest.mark.parametrize("kind", ["get", "step", "model"])
def test_ts_faster_than_the_serial_link_is_refused(arduino, clock, kind):
    """A ts the board cannot keep up with would save times at which nothing was sampled."""
    obj, run, _ = experiment(kind, "arduino", ts=0.00001, duration=0.1)
    with pytest.raises(ValueError, match="too short"):
        run()
    assert not any(cmd.startswith("S:") for cmd in arduino.sent)


def recorded(kind, obj):
    """Input and measured output, aligned the way they are saved."""
    if kind == "step":
        return np.array(obj.input["A0"][:-1]), np.array(obj.output["A0"][1:])
    return np.array(obj.inp_read[:-1]), np.array(obj.out_read[1:])


def follow_input(arduino, monkeypatch):
    """The plant repeats its input one sample later, and the identification is skipped."""
    arduino.plant = fakes.first_order(a=0)
    monkeypatch.setattr(SystemIdentification, "_try_identify", lambda *args: None)


@pytest.mark.parametrize("ts", [0.001, 0.005, 0.1])
@pytest.mark.parametrize("kind", ["step", "model"])
def test_slow_usb_does_not_shift_the_input(arduino, clock, monkeypatch, kind, ts):
    """Commands take 16 ms to arrive, so the board itself must apply each change at its sample."""
    follow_input(arduino, monkeypatch)
    if kind == "model" and ts == 0.001:
        ts = 0.003
    arduino.command_delay = round(0.016 / ts)
    obj, run, _ = experiment(kind, "arduino", ts=ts, duration=600 * ts)
    run()
    applied, measured = recorded(kind, obj)
    assert np.ptp(applied) == 5 and not arduino.late_output
    np.testing.assert_allclose(applied, measured, atol=0.01)


def test_input_is_right_when_frames_are_lost_around_the_step(arduino, clock, monkeypatch):
    follow_input(arduino, monkeypatch)
    arduino.lost = range(20, 30)  # the step is due at sample 25
    obj, run, _ = experiment("step", "arduino")
    with pytest.warns(UserWarning, match="dropped"):
        run()
    time, applied = np.array(obj.time_var["A0"]), np.array(obj.input["A0"])
    np.testing.assert_array_equal(applied, np.where(time >= 2.5, 5, 0))
    np.testing.assert_allclose(obj.output["A0"], np.where(time > 2.5, 5, 0), atol=0.01)


@pytest.mark.parametrize("kind", ["step", "model"])
def test_output_applied_late_is_reported(arduino, clock, monkeypatch, kind):
    follow_input(arduino, monkeypatch)
    obj, run, _ = experiment(kind, "arduino")
    real = arduino.write

    def write(message):
        real(message)
        if message.startswith(b"S:"):
            arduino.late_output = True

    monkeypatch.setattr(arduino, "write", write)
    with pytest.warns(UserWarning, match="output change too late"):
        run()


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("kind", ["get", "step", "model"])
def test_transport_delay_is_not_a_timing_error(arduino, nidaq, clock, monkeypatch, kind, board):
    """USB delivers the samples about 16 ms later, but the board timed them correctly."""
    arduino.plant = nidaq.plant = fakes.first_order(pin=9 if board == "arduino" else 0)
    period = 0.003 if kind == "model" and board == "arduino" else 0.001
    obj, run, _ = experiment(kind, board, ts=period, duration=200 * period)
    target = arduino if board == "arduino" else fakes.FakeTask
    real, state = target.read, dict(samples=0, start=None)

    def read(*args, **kwargs):
        """Block until the samples asked for exist and cross the USB cable."""
        data = real(*args, **kwargs)
        if state["start"] is None:
            state["start"] = clock.now
        state["samples"] += len(data) // 26 if board == "arduino" else len(data)
        clock.now = max(clock.now, state["start"] + state["samples"] * obj.ts + 0.016)
        return data

    monkeypatch.setattr(target, "read", read)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        run()
    assert state["samples"] == 201 and not [w for w in caught if "CANNOT trust" in str(w.message)]


def step_event(path, sample):
    events = json.loads((path / "timing.json").read_text())["output_events_us"]
    return dict(events)[sample] / 1e6


@pytest.mark.parametrize("kind", ["step", "model"])
def test_output_and_confirmed_input_clocks(kind, arduino, clock, tmp_path, monkeypatch):
    from pathlib import Path

    follow_input(arduino, monkeypatch)
    obj, run, _ = experiment(kind, "arduino")
    obj.path, obj.save = str(tmp_path), True
    arduino.jitter = {1: 8}
    run()
    folder = Path(obj.path)
    assert np.loadtxt(folder / "time.dat")[0] == 0.100008
    if kind == "step":
        assert step_event(folder, 0) == 0.0001
    else:
        assert np.loadtxt(folder / "input_time.dat")[0] == 0.0001


def test_step_keeps_actuation_across_lost_transition(arduino, clock, tmp_path, monkeypatch):
    from pathlib import Path

    follow_input(arduino, monkeypatch)
    obj, run, _ = experiment("step", "arduino")
    obj.path, obj.save = str(tmp_path), True
    arduino.lost = range(20, 30)
    with pytest.warns(UserWarning, match="dropped"):
        run()
    folder = Path(obj.path)
    assert np.loadtxt(folder / "time.dat")[19] == 3
    assert step_event(folder, 25) == 2.5001
    assert np.loadtxt(folder / "input.dat")[19] == 5
    assert np.loadtxt(folder / "output.dat")[19] == 5


def test_step_exports_applied_duty_instead_of_unreachable_command(
    arduino, clock, tmp_path, monkeypatch
):
    from pathlib import Path

    follow_input(arduino, monkeypatch)
    obj, run, _ = experiment("step", "arduino")
    obj.path, obj.save, obj.step_min, obj.step_max = str(tmp_path), True, -1, 8
    run()
    np.testing.assert_array_equal(np.unique(np.loadtxt(Path(obj.path) / "input.dat")), [0, 5])


@pytest.mark.parametrize("kind", ["step", "model"])
def test_first_received_frame_already_has_a_confirmed_input(
    kind, arduino, clock, tmp_path, monkeypatch
):
    from pathlib import Path

    follow_input(arduino, monkeypatch)
    arduino.lost = [0]
    obj, run, _ = experiment(kind, "arduino")
    obj.path, obj.save = str(tmp_path), True
    with pytest.warns(UserWarning, match="dropped"):
        run()
    folder = Path(obj.path)
    assert len(np.loadtxt(folder / "output.dat")) == 50
    assert np.loadtxt(folder / "time.dat")[0] == 0
    if kind == "step":
        assert step_event(folder, 0) == pytest.approx(-0.0999)
    else:
        assert np.loadtxt(folder / "input_time.dat")[0] == pytest.approx(-0.0999)


@pytest.mark.parametrize("kind", ["get", "step", "model"])
def test_disconnect_preserves_partial_record_without_automatic_analysis(
    arduino, clock, tmp_path, monkeypatch, kind
):
    import json
    from pathlib import Path

    import serial

    obj, run, _ = experiment(kind, "arduino")
    obj.path, obj.save = str(tmp_path), True
    read = arduino.read

    def disconnect(size):
        if arduino._seq >= 12:
            raise serial.SerialException("Disconnected")
        return read(size)

    monkeypatch.setattr(arduino, "read", disconnect)
    called = []
    monkeypatch.setattr(SystemIdentification, "_try_identify", lambda *args: called.append(True))
    with pytest.warns(UserWarning, match="Disconnected"):
        run()
    folder = Path(obj.path)
    meta = json.loads((folder / "timing.json").read_text())
    assert not meta["complete"] and not meta["valid"] and not called
    assert 0 < np.loadtxt(folder / "time.dat").size < obj.cycles


@pytest.mark.parametrize("kind", ["get", "step", "model"])
def test_persistent_nonempty_noise_stops_the_stream(arduino, clock, monkeypatch, kind):
    obj, run, _ = experiment(kind, "arduino")
    attempts = []

    def noise(size):
        attempts.append(size)
        if len(attempts) > 5:
            raise RuntimeError("unbounded serial read")
        return b"x" * size

    monkeypatch.setattr(arduino, "read", noise)
    with pytest.warns(UserWarning, match="Timeout waiting"):
        run()
    assert len(attempts) == 5 and not arduino.is_open and "0" in arduino.sent
