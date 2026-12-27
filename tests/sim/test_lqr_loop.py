import threading

import numpy as np
import pytest
from fakes import Plant

from pydaq.lqr_control import LQRControl

PINS = {"arduino": (["A0"], ["D9"], 9), "nidaq": (["ai0"], ["ao0"], 0)}
FILES = ["time", "states", "error", "control", "output"]


@pytest.fixture
def lqr(tmp_path, arduino, nidaq, clock):
    def make(board, plant=None, channels=None, ao_channels=None, **attrs):
        ai, ao, pin = PINS[board]
        arduino.plant = nidaq.plant = plant or Plant(0.9, 0.5, inputs=(pin,))
        control = LQRControl(ts=0.1, session_duration=5)
        control.channels, control.ao_channels = channels or ai, ao_channels or ao
        n, m = len(control.channels), len(control.ao_channels)
        control.A, control.B = np.eye(n) * 0.9, np.eye(n, m) * 0.5
        control.Q, control.R = np.eye(n), np.eye(m)
        control.use_reference, control.x_ref, control.u_eq = True, [2.0] * n, [0.4] * m
        control.path = str(tmp_path)
        for name, value in attrs.items():
            setattr(control, name, value)
        return control

    return make


def run(control, board):
    getattr(control, f"lqr_control_{board}")()


@pytest.mark.parametrize("mode", ["no", "realtime", "end"])
@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_tracks_reference(lqr, load, board, mode):
    control = lqr(board, plot_mode=mode)
    run(control, board)
    assert control.state_h[control.channels[0]][-1] == pytest.approx(2, abs=0.1)
    assert len(control.time_var) == 51
    for name in ("time", "states", "control", "output"):
        assert len(load(f"{name}.dat")) == 51


def test_arduino_saves_error(lqr, load):
    run(lqr("arduino"), "arduino")
    assert load("error.dat")[0] == -2


def test_nidaq_saves_error(lqr, tmp_path):
    from pathlib import Path

    obj = lqr("nidaq")
    run(obj, "nidaq")
    folder = Path(obj.path)
    assert folder.parent == tmp_path and folder.name.startswith("lqr_control_")
    assert [f.name for f in folder.glob("*.json")] == ["timing.json"]
    assert all((folder / f"{name}.dat").is_file() for name in FILES)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_two_states_with_trajectory(lqr, load, nidaq, board):
    pins = (9, 10) if board == "arduino" else (0, 1)
    plant = Plant(np.eye(2) * 0.9, np.eye(2) * 0.5, inputs=pins, outputs=(0, 1))
    names = (
        (["A0", "A1"], ["D9", "D10"]) if board == "arduino" else (["ai0", "ai1"], ["ao0", "ao1"])
    )
    control = lqr(
        board,
        plant,
        *names,
        x_ref=[[1.0, 2.0]] * 30 + [[2.0, 1.0]] * 2,
        u_eq=[[0.2, 0.4]] * 30 + [[0.4, 0.2]] * 2,
        C=[[1, 0], [0, 1], [1, 1]],
        D=np.zeros((3, 2)),
    )
    run(control, board)
    np.testing.assert_allclose(load("states.dat")[-1], [2, 1], atol=0.1)
    if board == "arduino":
        times = load("states_time.dat")
        np.testing.assert_allclose(times[:, 0], load("time.dat"))
        np.testing.assert_allclose(times[:, 1] - times[:, 0], 0.000060)
    np.testing.assert_allclose(load("output.dat")[-1], [2, 1, 3], atol=0.2)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_regulation_without_reference(lqr, load, nidaq, arduino, board):
    control = lqr(board, use_reference=False)
    run(control, board)
    assert not load("control.dat").any()


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_nothing_runs_with_wrong_dimensions(lqr, arduino, nidaq, errors, board):
    control = lqr(board, A=np.eye(3))
    run(control, board)
    assert errors and not arduino.sent and not nidaq.written


@pytest.mark.parametrize("board, last", [("arduino", "9:0"), ("nidaq", 0)])
def test_outputs_are_turned_off(lqr, arduino, nidaq, board, last):
    run(lqr(board), board)
    assert (arduino.sent if board == "arduino" else nidaq.written)[-1] == last


def test_bad_frame_is_skipped(lqr, arduino):
    """Bad frames are dropped, but the schedule and the trajectory keep following the clock (B54)."""
    trajectory = np.arange(51).reshape(-1, 1) * 0.1  # the reference is the time itself
    control = lqr("arduino", x_ref=trajectory, u_eq=np.full((51, 1), 0.4))
    arduino._stream_period_us = 100000
    arduino.bad = {10: b"x\r\n", 12: b"1,2\r\n"}
    with pytest.warns(UserWarning, match="Data parsing error"):
        run(control, "arduino")
    assert len(control.time_var) == 49
    reference = np.subtract(control.state_h["A0"], control.error_h["A0"])
    np.testing.assert_allclose(control.time_var, reference, atol=1e-6)
    assert control.time_var[-1] == pytest.approx(5.0)


@pytest.mark.parametrize("failure", ["wrong firmware", "busy port"])
def test_failed_connection_leaves_no_thread_error(lqr, arduino, monkeypatch, failure):
    crashes = []
    monkeypatch.setattr(threading, "excepthook", lambda args: crashes.append(args.exc_type))
    control = lqr("arduino")
    arduino.frame = b"hello\n" if failure == "wrong firmware" else None
    arduino.fail_open = failure == "busy port"
    with pytest.warns(UserWarning):
        run(control, "arduino")
    assert not crashes


def test_nidaq_without_driver(lqr, no_nidaq, errors, nidaq):
    run(lqr("nidaq"), "nidaq")
    assert errors and not nidaq.tasks


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_closing_the_plot_stops_control(lqr, monkeypatch, board, wait_for_close):
    control = lqr(board, session_duration=1000, plot_mode="realtime", save=False)
    monkeypatch.setattr(control, "_update_plot_lqr", lambda *a, **k: control._on_plot_close(None))
    run(control, board)
    assert control.plot_closed_by_user and len(control.time_var) < 10001


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_lqr_loop_emits_no_scalar_conversion_deprecation(lqr, board):
    """Extracting scalar control outputs must not trigger NumPy 2.x DeprecationWarning (B62)."""
    import warnings

    control = lqr(board, session_duration=0.3, save=False)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", DeprecationWarning)
        run(control, board)
    assert not [w for w in caught if issubclass(w.category, DeprecationWarning)]


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_hardware_output_y_uses_saturated_u(lqr, arduino, nidaq, board):
    """y = Cx + Du must use saturated u in [0, 5] V when D != 0 (B65)."""
    from fakes import constant

    arduino.plant = nidaq.plant = constant(ch0=0.0)
    control = lqr(
        board,
        C=np.array([[0.0]]),
        D=np.array([[1.0]]),
        use_reference=True,
        x_ref=np.array([[50.0]]),
        u_eq=np.array([[0.0]]),
        session_duration=0.2,
        save=False,
    )
    run(control, board)
    assert control.output_h["y1"][0] == pytest.approx(5.0)


def test_incomplete_serial_frame_is_skipped_without_thread_crash(lqr, arduino, monkeypatch):
    """An incomplete serial frame must warn and skip instead of crashing the LQR worker with IndexError (B66)."""
    crashes = []
    monkeypatch.setattr(threading, "excepthook", lambda args: crashes.append(args.exc_type))
    control = lqr("arduino", channels=["A2"], session_duration=0.4, save=False)
    arduino.bad = {4: b"100,200\r\n"}
    with pytest.warns(UserWarning, match="Data parsing error"):
        run(control, "arduino")
    assert not crashes and len(control.time_var) == 4


def test_realtime_plot_with_all_prefs_false_does_not_crash_or_deadlock(lqr):
    """plot_mode='realtime' with all plot_prefs False must not raise AttributeError or deadlock (B67)."""
    control = lqr(
        "nidaq",
        session_duration=0.2,
        plot_mode="realtime",
        plot_prefs={"y": False, "x": False, "e": False, "u": False},
        save=False,
    )
    run(control, "nidaq")
    assert len(control.time_var) == 3


def test_end_plot_preserves_arduino_pwm_axis(lqr, monkeypatch):
    """plot_mode='end' on Arduino LQR must pass show_pwm_axis=True to _start_updatable_plot_lqr (B68)."""
    seen = {}
    control = lqr("arduino", session_duration=0.2, plot_mode="end", save=False)
    orig = control._start_updatable_plot_lqr

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return orig(*args, **kwargs)

    monkeypatch.setattr(control, "_start_updatable_plot_lqr", spy)
    run(control, "arduino")
    assert seen.get("show_pwm_axis") is True


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_data_is_saved_before_the_final_plot(monkeypatch, lqr, tmp_path, board):
    """The final plot blocks, so closing the program there must not lose the experiment."""
    from pathlib import Path

    obj = lqr(board, plot_mode="end")
    saved = []
    monkeypatch.setattr(
        obj, "_show_final_plot", lambda: saved.append((Path(obj.path) / "output.dat").is_file())
    )
    run(obj, board)
    assert saved == [True]


def test_simulation_is_saved_before_the_final_plot(monkeypatch, lqr, tmp_path):
    from pathlib import Path

    control = lqr("arduino")
    saved = []
    monkeypatch.setattr(
        control,
        "_show_final_plot",
        lambda: saved.append((Path(control.path) / "output.dat").is_file()),
    )
    control.simulate_lqr()
    first = control.saved_path
    control.simulate_lqr()
    assert saved == [True, True]
    assert first != control.saved_path and first.parent == control.saved_path.parent == tmp_path


def test_lqr_tracks_confirmed_outputs_separately(lqr, tmp_path):
    import json
    from pathlib import Path

    control = lqr("arduino")
    run(control, "arduino")
    meta = json.loads((Path(control.path) / "timing.json").read_text())
    assert meta["commands_sent"] == 51
    assert meta["commands_confirmed"] == 50  # the final write has no next poll
    assert meta["round_trip_us"]["p99"] >= 0


def test_ni_lqr_uses_read_completion_before_slow_write(lqr, clock, monkeypatch, load):
    import fakes

    write = fakes.FakeWriter.write_one_sample

    def delayed(*args):
        clock.now += 0.025
        return write(*args)

    monkeypatch.setattr(fakes.FakeWriter, "write_one_sample", delayed)
    run(lqr("nidaq"), "nidaq")
    np.testing.assert_allclose(load("time.dat"), np.arange(51) * 0.1, atol=1e-10)
    np.testing.assert_allclose(load("control_time.dat"), np.arange(51) * 0.1 + 0.025)


def test_dimension_check_prints_nothing(capsys):
    control = LQRControl(ts=0.1, session_duration=5)
    control.channels, control.ao_channels = ["A0"], ["D3"]
    control.A, control.B = [[0.9]], [[0.1]]
    assert control._check_lqr_dimensions()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_repeated_runs_use_sibling_folders(lqr, board, tmp_path):
    obj = lqr(board)
    run(obj, board)
    first = obj.saved_path
    run(obj, board)
    assert first != obj.saved_path and first.parent == obj.saved_path.parent == tmp_path
    assert all((folder / "time.dat").is_file() for folder in (first, obj.saved_path))
