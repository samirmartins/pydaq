import numpy as np
import pytest
from fakes import Plant, first_order

from pydaq.open_loop_experiment import OpenLoopExperiment


@pytest.fixture
def step(tmp_path, arduino, nidaq, clock):
    def make(board, plant=None, **kwargs):
        pins = (9, 0) if board == "arduino" else (0, 0)
        plant = plant or first_order(K=0.8, a=0.7, pin=pins[0], ch=pins[1])
        arduino.plant = nidaq.plant = plant
        names = (["A0"], ["D9"]) if board == "arduino" else (["ai0"], ["ao0"])
        options = dict(
            ai_channels=names[0], ao_channels=names[1], ts=0.1, session_duration=5, step_time=1
        )
        obj = OpenLoopExperiment(**{**options, **kwargs})
        obj.path = str(tmp_path)
        return obj

    return make


def run(obj, board):
    getattr(obj, f"open_loop_experiment_{board}")()


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_prbs_design_baseline_from_a_confirmed_step(step, board):
    from pydaq.utils.prbs_design import design_prbs
    from pydaq.utils.prbs_step import estimate_step, session_step_recording

    period, tau = 0.04, 0.6
    pin = 9 if board == "arduino" else 0
    plant = first_order(K=0.7, a=np.exp(-period / tau), pin=pin)
    experiment = step(board, plant, ts=period, session_duration=6, step_time=1.2, step_max=4)
    run(experiment, board)
    target = (
        ("arduino", experiment.com_port, "A0", "D9", "")
        if board == "arduino"
        else ("nidaq", experiment.device, "ai0", "ao0", "Diff")
    )
    data, edge = session_step_recording(experiment, target)
    estimate = estimate_step(*data, transition_time=edge)
    assert estimate.transition == pytest.approx(1.2, abs=period)
    assert estimate.tau == pytest.approx(tau, rel=0.12)
    assert estimate.settling_time == pytest.approx(3 * tau, abs=0.18)
    design = design_prbs(estimate.tau, estimate.settling_time, period, 12, periods=2)
    assert estimate.tau / 10 <= design.bit_duration <= estimate.tau / 3
    assert design.period_samples * period >= estimate.settling_time and design.duration <= 12


@pytest.mark.parametrize("mode", ["no", "realtime", "end"])
@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_open_loop_experiment(step, load, tmp_path, board, mode):
    obj = step(board, plot_mode=mode)
    run(obj, board)
    ai, ao = obj.channels[0], obj.ao_channels[0]
    assert ao and obj.input[ai] == [0] * 10 + [5] * 41
    output = np.array(obj.output[ai])
    assert np.all(np.diff(output) >= -0.01) and output[-1] == pytest.approx(4, abs=0.05)
    # Arduino drops the last input and the first output to align the samples.
    assert len(load("output.dat")) == (50 if board == "arduino" else 51)
    assert len(load("input.dat")) == len(load("time.dat")) == len(load("output.dat"))
    from pathlib import Path

    folder = Path(obj.path)
    assert folder.parent == tmp_path and folder.name.startswith("step_response_")
    assert [f.name for f in folder.glob("*.json")] == ["timing.json"]
    assert not (folder / "input_time.dat").exists()
    if mode != "no":
        import json

        timing = json.loads((folder / "timing.json").read_text())
        edge = (
            timing["output_events_us"][-1][1] / 1e6 if board == "arduino" else timing["step_time_s"]
        )
        _assert_step_plot(obj, load("time.dat"), edge)
        assert obj.ax.getAxis("right").isVisible() == (board == "arduino")


def _assert_step_plot(obj, times, edge):
    ch = obj.channels[0]
    plot = obj.fig.plot_widget
    measured = plot.curve(f"y1:{ch}")
    excitation = plot.curve(f"y2:{ch}")
    x, u = excitation.getOriginalDataset()
    changes = np.flatnonzero(np.diff(u)) + 1
    assert excitation.opts["stepMode"] == "right"
    assert measured.opts["stepMode"] is None
    t_arr = np.asarray(times, dtype=np.float64)
    expected_edge = t_arr[
        np.clip(np.searchsorted(t_arr, edge, side="right") - 1, 0, t_arr.size - 1)
    ]
    assert x[changes] == pytest.approx([expected_edge])
    np.testing.assert_allclose(measured.getOriginalDataset()[0], times)


@pytest.mark.parametrize("mode", ["no", "realtime", "end"])
@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_pid_tuning_from_step(step, board, mode):
    from pydaq.guis.realtime_plot import get_open_plot_windows

    pin, ch = (9, 0) if board == "arduino" else (0, 0)
    # Reaction-curve tuning needs a transport delay, otherwise L is zero.
    plant = Plant(A=0.9, B=0.08, inputs=(pin,), outputs=(ch,), delay=6)
    obj = step(board, plant=plant, ts=0.05, plot_mode=mode)
    obj.calculate_pid, obj.sintony_type = True, 2
    run(obj, board)
    gains = obj.pid_parameters[obj.channels[0]]
    assert len(gains) == 3 and all(g > 0 for g in gains)
    if mode == "no":
        assert not get_open_plot_windows()
    else:
        assert get_open_plot_windows() == [obj.fig]
        plot = obj.fig.plot_widget
        assert plot.curve("tan").getData()[0].size > 0
        obj.fig._show_stats()
        assert obj.fig.stats.text().startswith(
            f"Samples {len(plot.curve('y1:' + obj.channels[0]).getOriginalDataset()[0])}  "
        )
        assert "Period 50 ms" in obj.fig.stats.text()
        heading = plot.panel("main").titleLabel.text
        assert all(f"{name} {gain:.6g}" in heading for name, gain in zip(("Kp", "Ki", "Kd"), gains))


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_unknown_controller_type_is_refused_before_the_experiment(step, arduino, nidaq, board):
    obj = step(board)
    obj.calculate_pid, obj.sintony_type = True, "PD"
    with pytest.raises(ValueError, match="sintony_type"):
        run(obj, board)
    assert not arduino.sent and not nidaq.written


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_tuning_skips_too_short_records(step, board):
    from pydaq.guis.realtime_plot import get_open_plot_windows

    obj = step(board, session_duration=0.1, plot_mode="end")
    obj.calculate_pid = True
    run(obj, board)
    assert obj.pid_parameters == {}
    assert get_open_plot_windows() == [obj.fig]
    assert "tan" not in obj.fig.plot_widget._curves


def _tuning_limits(obj, board, monkeypatch):
    seen = []
    obj.calculate_pid = True
    monkeypatch.setattr(obj, "get_parameters", lambda *a: seen.append(a[4:6]) or (0, 0, 0, a[0]))
    run(obj, board)
    return seen[0]


def test_nidaq_tuning_uses_step_limits(step, monkeypatch):
    obj = step("nidaq", step_min=1, step_max=2)
    assert _tuning_limits(obj, "nidaq", monkeypatch) == (1, 2)


def test_arduino_tuning_uses_step_limits(step, monkeypatch):
    obj = step("arduino", step_min=1, step_max=2)
    assert _tuning_limits(obj, "arduino", monkeypatch) == (1, 2)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_tuning_requires_one_input_and_output(step, board):
    obj = step(board)
    obj.calculate_pid, obj.channels = True, ["A0", "A1"]
    with pytest.raises(ValueError, match="SISO"):
        run(obj, board)


@pytest.mark.parametrize(
    "board, ai, ao, pins",
    [
        ("arduino", ["A0", "A1"], ["D9", "D10"], (9, 10)),
        ("nidaq", ["ai0", "ai1"], ["ao0", "ao1"], (0, 1)),
    ],
)
def test_multichannel(step, arduino, nidaq, load, board, ai, ao, pins):
    plant = Plant(A=np.diag([0.5, 0.5]), B=np.diag([0.5, 0.2]), inputs=pins, outputs=(0, 1))
    obj = step(board, plant=plant, ai_channels=ai, ao_channels=ao, plot_mode="realtime")
    run(obj, board)
    np.testing.assert_allclose([obj.output[c][-1] for c in ai], [5, 2], atol=0.05)
    assert load("output.dat").shape[1] == 2
    if board == "arduino":
        assert "Q:10,9:255,10:255" in arduino.sent
    else:
        assert np.allclose(np.asarray(nidaq.written[0])[:, -1], [5.0, 5.0])


def test_arduino_step_schedules_all_mega_outputs_at_the_same_sample(step, arduino):
    pins = range(2, 54)
    arduino.board = "MEGA2560,16,70"
    obj = step("arduino", ao_channels=[f"D{pin}" for pin in pins], save=False)

    obj.open_loop_experiment_arduino()

    changes = {0: {}, 10: {}}
    for command in arduino.sent:
        if command.startswith("Q:"):
            sample, *pairs = command[2:].split(",")
            assert len(pairs) <= 12
            changes[int(sample)].update(tuple(map(int, pair.split(":"))) for pair in pairs)
    assert changes == {0: dict.fromkeys(pins, 0), 10: dict.fromkeys(pins, 255)}
    assert [sample for sample, _ in obj.timing.events] == [0, 10]
    assert obj.timing.valid
    assert arduino.sent[-1] == "0" and not any(arduino.duty.values()) and not arduino.is_open


@pytest.mark.parametrize(
    ("board", "baud", "tick_us", "ts", "minimum"),
    [
        ("MEGA2560,16,70", 1000000, 1.0, 0.001, None),
        ("MEGA2560,16,70", 500000, 1.0, 0.001, "0.00109 s"),
        ("MEGA2560,16,70", 500000, 1.01, 0.00109, "0.0011009 s"),
        ("LEONARDO,12,30", None, 1.0, 0.001, None),
    ],
)
def test_arduino_step_admission_uses_link_and_programmed_period(
    step,
    arduino,
    monkeypatch,
    board,
    baud,
    tick_us,
    ts,
    minimum,
):
    arduino.board = board
    arduino.pydaq4 = True
    arduino.tick_us = tick_us
    obj = step(
        "arduino", ao_channels=["D9", "D12"], ts=ts, session_duration=10, step_time=3, save=False
    )
    monkeypatch.setattr(obj, "_verify_arduino_firmware", lambda: True)
    monkeypatch.setattr("pydaq.utils.arduino_blocks.negotiate_link", lambda *_: baud)

    if minimum:
        with pytest.warns(UserWarning, match=f"use ts >= {minimum}"):
            obj.open_loop_experiment_arduino()
        assert obj.arduino_step_state == "rejected"
        assert f"{baud} baud" in obj.arduino_step_error
        assert not any(command.startswith("S:") for command in arduino.sent)
    else:
        obj.open_loop_experiment_arduino()
        assert obj.arduino_step_state == "complete" and obj.timing.valid
        assert len(obj.time_var["A0"]) == 10001
        assert obj.time_var["A0"][-1] == pytest.approx(10.0)
        assert "S:1000,1,7" in arduino.sent
        assert "Q:3000,9:255,12:255" in arduino.sent


def test_step_performance_profile_keeps_multichannel_timing(step, arduino, monkeypatch, tmp_path):
    import json

    arduino.pydaq4 = True
    arduino.tick_us = 1.0
    obj = step(
        "arduino",
        ai_channels=["A0", "A1"],
        ts=0.0011,
        session_duration=0.1,
        step_time=0.02,
        adc_profile="performance",
    )
    monkeypatch.setattr(obj, "_verify_arduino_firmware", lambda: True)
    monkeypatch.setattr("pydaq.utils.arduino_blocks.negotiate_link", lambda *_: 1_000_000)
    run(obj, "arduino")
    from pathlib import Path

    assert "S:1100,3,4" in arduino.sent and obj.timing.valid
    assert json.loads((Path(obj.path) / "timing.json").read_text())["adc_profile"] == "performance"


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_outputs_are_turned_off(step, arduino, nidaq, board):
    obj = step(board)
    if board == "arduino":
        build = arduino._make_v2_frame

        def corrupt(mask):
            frame = bytearray(build(mask))
            if arduino._seq == 5:
                frame[-1] ^= 0xFF
            return frame

        arduino._make_v2_frame = corrupt
        with pytest.warns(UserWarning, match="checksum"):
            run(obj, board)
        assert arduino.sent[-1] == "0" and not any(arduino.duty.values()) and not arduino.is_open
    else:
        run(obj, board)
        assert nidaq.written[-1] == 0 and nidaq.closed == len(nidaq.tasks)


@pytest.mark.parametrize("unsupported", ["ao-clock", "ai-clock", "start-trigger"])
def test_ni_step_falls_back_to_software_for_both_directions(
    step, nidaq, clock, monkeypatch, tmp_path, unsupported
):
    import json

    from fakes import FakeTask, _FakeStartTrigger
    from nidaqmx.constants import SampleTimingType
    from nidaqmx.errors import DaqError

    from pydaq.guis.workbench import session_report

    write, read = FakeTask.write, FakeTask.read
    reads = []

    def write_with_latency(task, value, **kwargs):
        if task.timing.configured:
            pytest.fail("A hardware-timed output was armed after synchronization failed")
        if value == 5:
            clock.now += 0.012
        return write(task, value, **kwargs)

    def read_with_latency(task, *args, **kwargs):
        reads.append((getattr(task.timing, "samp_timing_type", None), args, kwargs))
        clock.now += 0.001
        return read(task, *args, **kwargs)

    def reject_trigger(*args, **kwargs):
        raise DaqError("AI StartTrigger cannot be routed to AO", -89120)

    if unsupported == "ao-clock":
        nidaq.ao_hw_timed = False
    elif unsupported == "ai-clock":
        monkeypatch.setattr(
            "pydaq.open_loop_experiment.configure_ai_continuous", lambda *a, **k: False
        )
    else:
        monkeypatch.setattr(_FakeStartTrigger, "cfg_dig_edge_start_trig", reject_trigger)
    monkeypatch.setattr(FakeTask, "write", write_with_latency)
    monkeypatch.setattr(FakeTask, "read", read_with_latency)
    obj = step("nidaq", ts=1, plot_mode="end")
    run(obj, "nidaq")
    from pathlib import Path

    assert reads == [(SampleTimingType.ON_DEMAND, (), {})] * 6
    assert nidaq.written == [0, 5, 0]
    timing = json.loads((Path(obj.path) / "timing.json").read_text())
    assert timing["source"] == "host read completion"
    assert timing["output_source"] == "host write completion"
    assert timing["paired"] and timing["regular"] and timing["valid"]
    assert timing["rate_hz"] is None
    assert timing["step_time_s"] == pytest.approx(1.013)
    assert "output_events_s" not in timing
    assert obj.time_var["ai0"][1] < timing["step_time_s"] < obj.time_var["ai0"][2]
    _assert_step_plot(obj, obj.time_var["ai0"], timing["step_time_s"])
    assert "Timing   Valid" in session_report(obj)


def test_wrong_firmware(step, arduino):
    arduino.frame = b"hello\n"
    obj = step("arduino")
    with pytest.warns(UserWarning, match="Firmware not detected.*Tools > Hardware Setup"):
        run(obj, "arduino")
    assert obj.output["A0"] == []


def test_busy_port(step, arduino):
    arduino.fail_open = True
    with pytest.warns(UserWarning, match="Failed to open serial port"):
        run(step("arduino"), "arduino")


def test_nidaq_without_driver(step, no_nidaq, errors, nidaq):
    run(step("nidaq"), "nidaq")
    assert errors and not nidaq.tasks


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_closing_the_plot_stops_the_experiment(step, monkeypatch, board, wait_for_close):
    obj = step(board, session_duration=1000, plot_mode="realtime")
    monkeypatch.setattr(obj, "_update_plot", lambda *a, **k: obj._on_plot_close(None))
    run(obj, board)
    assert obj.plot_closed_by_user and len(obj.output[obj.channels[0]]) < 10001
    if board == "arduino":
        assert obj.arduino_step_state == "cancelled"


def test_default_channels():
    board, nidaq = OpenLoopExperiment(device="Arduino"), OpenLoopExperiment()
    assert (board.channels, board.ao_channels) == (["A0"], ["D9"])
    assert (nidaq.channels, nidaq.ao_channels) == (["ai0"], ["ao0"])


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_data_is_saved_before_the_final_plot(monkeypatch, step, tmp_path, board):
    """The final plot blocks, so closing the program there must not lose the experiment."""
    from pathlib import Path

    obj = step(board, plot_mode="end")
    saved = []
    monkeypatch.setattr(
        obj, "_show_final_plot", lambda: saved.append((Path(obj.path) / "output.dat").is_file())
    )
    run(obj, board)
    assert saved == [True]


@pytest.mark.parametrize("ao_hw_timed", [True, False])
@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_falling_step(step, nidaq, board, ao_hw_timed):
    nidaq.ao_hw_timed = ao_hw_timed
    obj = step(
        board, plant=first_order(a=0, pin=9 if board == "arduino" else 0), step_min=5, step_max=0
    )
    run(obj, board)
    applied, measured = obj.input[obj.channels[0]], obj.output[obj.channels[0]]
    assert applied == [5] * 10 + [0] * 41
    if (
        board == "nidaq" and not ao_hw_timed
    ):  # the simulated plant only moves when the output is written
        assert nidaq.written[:2] == [5, 0]
    else:
        assert measured[5] == pytest.approx(5) and measured[-1] == pytest.approx(0)
    limits = [t.ao_channels.config for t in nidaq.tasks if t.ao_channels.names]
    assert all(c["min_val"] < c["max_val"] for c in limits)


def test_step_uses_actual_shared_scan_clock(step, monkeypatch, tmp_path, nidaq):
    import json

    import fakes

    monkeypatch.setattr(fakes._FakeTiming, "samp_clk_rate", 10.4)
    obj = step("nidaq")
    run(obj, "nidaq")
    from pathlib import Path

    times = np.arange(51) / 10.4
    folder = Path(obj.path)
    np.testing.assert_array_equal(np.loadtxt(folder / "time.dat"), times)
    np.testing.assert_array_equal(obj.input_time, times)
    timing = json.loads((folder / "timing.json").read_text())
    assert timing["step_time_s"] == pytest.approx(times[np.searchsorted(times, 1)])
    np.testing.assert_array_equal(obj.input["ai0"], np.where(times >= 1, 5, 0))
    assert nidaq.tasks[0].timing.source == "/Dev1/ai/SampleClock"


@pytest.mark.parametrize("late", [False, True], ids=["valid-step", "missed-deadline"])
def test_ni_pid_tuning_with_software_step_timing(step, nidaq, tmp_path, monkeypatch, clock, late):
    import json

    from fakes import FakeTask
    from nidaqmx.constants import SampleTimingType

    nidaq.ao_hw_timed = False
    plant = Plant(A=0.9, B=0.08, inputs=(0,), delay=6)
    obj = step("nidaq", plant=plant, ts=0.05, plot_mode="no" if late else "end")
    obj.calculate_pid, obj.sintony_type = True, "PID"
    write = FakeTask.write
    read = FakeTask.read
    read_modes = []
    advance_plant = plant.latch

    def read_on_demand(task, *args, **kwargs):
        read_modes.append(getattr(task.timing, "samp_timing_type", None))
        clock.now += 0.001
        advance_plant({0: nidaq.ao_now["Dev1/ao0"]})
        return read(task, *args, **kwargs)

    def write_with_delay(task, value, **kwargs):
        if nidaq.written and value == nidaq.written[-1]:
            clock.now += 0.06
        elif value == 5:
            clock.now += 0.06 if late else 0.002
        return write(task, value, **kwargs)

    monkeypatch.setattr(plant, "latch", lambda volts: None)
    monkeypatch.setattr(FakeTask, "read", read_on_demand)
    monkeypatch.setattr(FakeTask, "write", write_with_delay)
    from pathlib import Path

    run(obj, "nidaq")
    timing = json.loads((Path(obj.path) / "timing.json").read_text())
    assert read_modes and all(mode is SampleTimingType.ON_DEMAND for mode in read_modes)
    assert timing["source"] == "host read completion"
    assert timing["rate_hz"] is None
    assert nidaq.written == [0, 5, 0]
    assert timing["host_overruns"] == int(late)
    assert timing["step_time_s"] == pytest.approx(1.061 if late else 1.003)
    assert obj.input_time == [0] * 20 + [timing["step_time_s"]] * 81
    if late:
        assert not obj.pid_parameters
        assert "deadline" in obj.pid_tuning_notice
    else:
        assert timing["valid"] and timing["regular"]
        assert all(gain > 0 for gain in obj.pid_parameters["ai0"])
        assert obj.time_var["ai0"][20] < timing["step_time_s"] < obj.time_var["ai0"][21]
        _assert_step_plot(obj, obj.time_var["ai0"], timing["step_time_s"])


def test_final_notice_explains_skipped_tuning_on_incomplete_record(step, arduino):
    from pydaq.guis.workbench import session_report

    obj = step("arduino", save=False)
    obj.calculate_pid = True
    arduino.lost = (20,)
    with pytest.warns(UserWarning, match="dropped"):
        run(obj, "arduino")
    assert not obj.pid_parameters
    assert any(
        "PID tuning skipped" in line and "incomplete" in line for line in session_report(obj)
    )


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_tuning_plot_shows_only_the_tangent_between_response_endpoints(step, monkeypatch, board):
    from pydaq.guis.realtime_plot import RealtimePlotWidget

    pin = 9 if board == "arduino" else 0
    plant = Plant(A=0.9, B=0.08, inputs=(pin,), outputs=(0,), delay=6)
    obj = step(board, plant=plant, ts=0.05, plot_mode="end")
    obj.calculate_pid = True
    curves = {}
    update = RealtimePlotWidget.update_curve

    def track(plot, curve, x, y, **kwargs):
        if curve in {f"y1:{obj.channels[0]}", "tan"}:
            curves[curve] = np.asarray(y)
        return update(plot, curve, x, y, **kwargs)

    monkeypatch.setattr(RealtimePlotWidget, "update_curve", track)
    run(obj, board)
    response, tangent = curves[f"y1:{obj.channels[0]}"], curves["tan"]
    low, high = sorted([response[0], response[-1]])
    assert 2 <= len(tangent) < len(response)
    assert np.all((low <= tangent) & (tangent <= high))
    assert np.all(np.diff(tangent) > 0)


def test_invalid_arduino_timer_cannot_open_the_port(step, arduino):
    obj = step("arduino", ts=1e-8)
    with pytest.raises(ValueError, match="timer range"):
        obj.open_loop_experiment_arduino()
    assert not arduino.is_open and not arduino.sent


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_too_few_aligned_step_samples_cannot_produce_pid_gains(step, board):
    # The first Arduino scan precedes confirmation of the first applied command.
    duration = 0.2 if board == "arduino" else 0.1
    obj = step(board, save=False, ts=0.1, session_duration=duration, step_time=0.1)
    obj.calculate_pid = True
    with pytest.warns(UserWarning, match="PID tuning skipped"):
        run(obj, board)
    assert not obj.pid_parameters
    assert "fewer than three" in obj.pid_tuning_notice


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_open_loop_experiment_runs_arbitrary_stimulus_and_saves_folder(
    step, arduino, nidaq, tmp_path, board
):
    import json

    t = np.arange(20) * 0.05
    wave = 2.5 + 2.0 * np.sin(2.0 * np.pi * 0.5 * t)
    ai = ["A0", "A1"] if board == "arduino" else ["ai0", "ai1"]
    ao = ["D3"] if board == "arduino" else ["ao0"]
    obj = step(board, ai_channels=ai, ao_channels=ao, ts=0.05, input_signal=wave, save=True)
    obj.calculate_pid = True  # Must be skipped automatically for non-step stimulus
    run(obj, board)

    assert obj.saved_path is not None
    assert obj.saved_path.parent == tmp_path
    assert obj.saved_path.name.startswith("open_loop_experiment_")
    assert [f.name for f in obj.saved_path.glob("*.json")] == ["timing.json"]
    assert "output_events_s" not in json.loads((obj.saved_path / "timing.json").read_text())
    for name in ("time.dat", "input.dat", "output.dat"):
        assert (obj.saved_path / name).is_file()
    assert not getattr(obj, "pid_parameters", None)
    assert len(obj.output[ai[0]]) == len(wave)
    assert len(obj.output[ai[1]]) == len(wave)
    saved_out = np.loadtxt(obj.saved_path / "output.dat")
    assert saved_out.shape == (len(wave) - 1 if board == "arduino" else len(wave), 2)


@pytest.mark.parametrize("mode", ["realtime", "end"])
def test_open_loop_records_and_plots_sent_pwm(step, arduino, mode):
    wave = [2.5, 1.5, 2.5, 1.5, 2.5]
    obj = step("arduino", ts=0.05, input_signal=wave, save=True, plot_mode=mode)
    run(obj, "arduino")

    commands = [cmd for cmd in arduino.sent if cmd.startswith("Q:")]
    assert commands == [f"Q:{i},9:{duty}" for i, duty in enumerate([128, 76, 128, 76, 128])]
    # The last command has no subsequent ADC scan to pair with it.
    expected = np.array([128, 76, 128, 76]) * 5 / 255
    np.testing.assert_allclose(np.loadtxt(obj.saved_path / "input.dat"), expected, atol=5e-7)
    _, plotted = obj.fig.plot_widget.curve("y2:A0").getOriginalDataset()
    np.testing.assert_allclose(plotted[: len(expected)], expected)


def test_open_loop_arduino_rejects_out_of_range_stimulus(step, arduino):
    obj = step("arduino", ao_channels=["D3"], ts=0.05, input_signal=[-0.5, 2.5, 5.5], save=False)
    with pytest.raises(ValueError, match=r"\[0, 5\] V"):
        obj.open_loop_experiment_arduino()


def test_open_loop_nidaq_software_paced_arbitrary_stimulus(step, nidaq, clock, monkeypatch):
    import json

    from fakes import FakeTask

    write = FakeTask.write

    def delayed_write(task, value, **kwargs):
        clock.now += 0.012
        return write(task, value, **kwargs)

    monkeypatch.setattr(FakeTask, "write", delayed_write)
    nidaq.ao_hw_timed = False
    wave = np.array([0.0, 2.0, 2.0, 4.0, 1.0])
    obj = step("nidaq", ao_channels=["ao0"], ts=0.1, input_signal=wave, save=True)
    obj.open_loop_experiment_nidaq()
    assert len(obj.output["ai0"]) == len(wave)
    np.testing.assert_allclose(obj.input["ai0"], wave)
    np.testing.assert_allclose(np.loadtxt(obj.saved_path / "time.dat"), np.arange(5) * 0.1)
    np.testing.assert_allclose(np.loadtxt(obj.saved_path / "input.dat"), wave)
    timing = json.loads((obj.saved_path / "timing.json").read_text())
    np.testing.assert_allclose(
        timing["output_events_s"], [[0, 0], [1, 0.112], [3, 0.312], [4, 0.412]]
    )


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_repeated_runs_use_sibling_folders(step, board, tmp_path):
    obj = step(board)
    run(obj, board)
    first = obj.saved_path
    run(obj, board)
    assert first != obj.saved_path and first.parent == obj.saved_path.parent == tmp_path
    assert all((folder / "time.dat").is_file() for folder in (first, obj.saved_path))
