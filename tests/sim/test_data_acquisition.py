import numpy as np
import pytest
from fakes import constant
from scipy.signal import butter, lfilter

from pydaq.data_acquisition import DataAcquisition


@pytest.fixture
def get_arduino(tmp_path, arduino, clock):
    arduino.plant = constant(ch0=2.5, ch2=1.0)
    data = DataAcquisition(device="Arduino", channels=["A0", "A2"], ts=0.1, session_duration=1)
    data.path = str(tmp_path)
    return data


@pytest.fixture
def get_nidaq(tmp_path, nidaq, clock):
    def make(channels, **kwargs):
        nidaq.plant = constant(ch0=2.5, ch1=1.0)
        data = DataAcquisition(channels=channels, ts=0.1, session_duration=1, **kwargs)
        data.path = str(tmp_path)
        return data

    return make


@pytest.mark.parametrize("mode", ["no", "realtime", "end"])
def test_arduino_acquisition(get_arduino, load, mode):
    get_arduino.plot_mode = mode
    get_arduino.data_acquisition_arduino()
    np.testing.assert_allclose(get_arduino.data["A0"], np.full(11, 2.5), atol=5 / 1023)
    np.testing.assert_allclose(get_arduino.data["A2"], np.full(11, 1.0), atol=5 / 1023)
    np.testing.assert_allclose(load("time.dat")[:, 0], np.arange(11) * 0.1, atol=1e-6)
    assert load("data.dat").shape == (11, 2)


def test_bad_frame_is_skipped(get_arduino, arduino):
    """Corrupted binary frame is rejected by checksum and parser resyncs cleanly."""
    build = arduino._make_v2_frame

    def corrupt(mask):
        frame = bytearray(build(mask))
        if arduino._seq == 2:
            frame[-1] ^= 0xFF
        return frame

    arduino._make_v2_frame = corrupt
    with pytest.warns(UserWarning, match="checksum"):
        get_arduino.data_acquisition_arduino()
    np.testing.assert_allclose(get_arduino.time_var["A0"], np.delete(np.arange(11), 1) * 0.1)


def test_nidaq_high_rate_10khz_hardware_timed_chunks(get_nidaq, nidaq):
    """NI-DAQ DataAcquisition must configure hardware clock and acquire 10 kHz in chunks."""
    data = get_nidaq(["ai0", "ai1"], save=False, plot_mode="no")
    data.ts = 0.0001
    data.session_duration = 0.1
    data.data_acquisition_nidaq()
    task = nidaq.tasks[-1]
    assert task.timing.configured is True
    assert task.timing.rate == pytest.approx(10000.0)
    assert len(data.data["ai0"]) == 1001
    np.testing.assert_allclose(data.time_var["ai0"][:5], np.arange(5) * 0.0001, atol=1e-9)


def test_arduino_high_rate_v2_binary_stream(get_arduino, arduino):
    """Arduino DataAcquisition must use v2 S: binary stream at 1 kHz and stop cleanly with 0."""
    get_arduino.ts = 0.001
    get_arduino.session_duration = 0.1
    get_arduino.save = False
    get_arduino.data_acquisition_arduino()
    assert "S:1000,5" in arduino.sent
    assert arduino.sent[-1] == "0"
    assert len(get_arduino.data["A0"]) == 101
    np.testing.assert_allclose(get_arduino.time_var["A0"][:5], np.arange(5) * 0.001, atol=1e-9)


def test_wrong_firmware(get_arduino, arduino):
    arduino.frame = b"hello\n"
    with pytest.warns(UserWarning, match="Firmware not detected.*Tools > Hardware Setup"):
        get_arduino.data_acquisition_arduino()
    assert get_arduino.data["A0"] == [] and not arduino.is_open


def test_busy_port(get_arduino, arduino):
    arduino.fail_open = True
    with pytest.warns(UserWarning, match="Failed to open serial port"):
        get_arduino.data_acquisition_arduino()
    assert not get_arduino.acquisition_running and get_arduino.data["A0"] == []


FILTERS = [[0.25, 0.25, 0.25, 0.25], butter(2, 0.3), ([0.2], [1.0, -0.8]), ([0.2, 0.3], [1.0])]


@pytest.mark.parametrize(
    "coeffs", FILTERS, ids=["fir", "iir", "longer-denominator", "longer-numerator"]
)
@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_filtered_data(get_arduino, get_nidaq, load, tmp_path, board, coeffs):
    data = get_arduino if board == "arduino" else get_nidaq(["ai0", "ai1"])
    data.plot_mode = "realtime"
    getattr(data, f"data_acquisition_{board}")(filter_coefs=coeffs)
    b, a = coeffs if isinstance(coeffs, tuple) else (coeffs, 1)
    for ch in data.channels:
        np.testing.assert_allclose(data.data_filtered[ch], lfilter(b, a, data.data[ch]))
    assert load("data_filtered.dat").shape == (11, 2)
    saved = load("filter_coeffs.dat")
    if isinstance(coeffs, tuple):
        from itertools import zip_longest

        np.testing.assert_allclose(saved, list(zip_longest(b, a, fillvalue=0)), atol=1e-6)
    else:
        np.testing.assert_allclose(saved, b, atol=1e-6)


@pytest.mark.parametrize("mode", ["no", "realtime", "end"])
@pytest.mark.parametrize("channels", [["ai0"], ["ai0", "ai1"]])
def test_nidaq_acquisition(get_nidaq, nidaq, load, channels, mode):
    data = get_nidaq(channels, plot_mode=mode, terminal="RSE")
    data.data_acquisition_nidaq()
    for channel, volts in zip(channels, (2.5, 1.0)):
        np.testing.assert_allclose(data.data[channel], np.full(11, volts))
    task = nidaq.tasks[-1]
    assert task.ai_channels.names == [f"Dev1/{c}" for c in channels] and nidaq.closed == 1
    assert task.ai_channels.config["terminal_config"].name == "RSE"
    assert len(load("data.dat")) == 11


def test_nidaq_without_driver(get_nidaq, no_nidaq, errors, nidaq):
    get_nidaq(["ai0"]).data_acquisition_nidaq()
    assert "NI-DAQmx" in errors[0] and not nidaq.tasks


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_closing_the_plot_stops_acquisition(
    get_arduino, get_nidaq, monkeypatch, tmp_path, board, wait_for_close
):
    data = get_arduino if board == "arduino" else get_nidaq(["ai0"])
    data.plot_mode, data.session_duration = "realtime", 1000
    monkeypatch.setattr(data, "_update_plot", lambda *a, **k: data._on_plot_close(None))
    getattr(data, f"data_acquisition_{board}")()
    samples = len(data.data[data.channels[0]])
    assert data.plot_closed_by_user and 0 < samples < 10001
    from pathlib import Path

    saved = Path(data.path)
    assert saved.parent == tmp_path and saved.name.startswith("data_acquisition_")
    assert [f.name for f in saved.glob("*.json")] == ["timing.json"]
    assert np.loadtxt(saved / "data.dat", ndmin=2).shape[0] == samples


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_saves_data_before_showing_final_plot(get_arduino, get_nidaq, monkeypatch, tmp_path, board):
    """time.dat and data.dat must already be saved to disk before _show_final_plot blocks."""
    from pathlib import Path

    data = get_arduino if board == "arduino" else get_nidaq(["ai0"])
    data.plot_mode = "end"
    saved_before_plot = []

    def spy_show_final():
        folder = Path(data.path)
        saved_before_plot.append(((folder / "time.dat").is_file(), (folder / "data.dat").is_file()))

    monkeypatch.setattr(data, "_show_final_plot", spy_show_final)
    getattr(data, f"data_acquisition_{board}")()
    assert saved_before_plot == [(True, True)]


@pytest.mark.parametrize("kind", ["fir", "iir"])
@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_realtime_stateful_filtering_matches_full_lfilter(get_arduino, get_nidaq, board, kind):
    """Streaming real-time filter must match scipy.signal.lfilter over the full signal."""
    from scipy.signal import butter, firwin, lfilter

    data = get_arduino if board == "arduino" else get_nidaq(["ai0"])
    data.plot_mode = "realtime"
    data.save = False
    coefs = firwin(11, 0.25) if kind == "fir" else butter(2, 0.25)
    getattr(data, f"data_acquisition_{board}")(filter_coefs=coefs)
    ch = data.channels[0]
    raw = np.asarray(data.data[ch], dtype=float)
    expected = (
        lfilter(coefs[0], coefs[1], raw) if isinstance(coefs, tuple) else lfilter(coefs, 1.0, raw)
    )
    np.testing.assert_allclose(data.data_filtered[ch], expected, rtol=1e-12, atol=1e-12)


def test_default_arduino_channels_without_device_kwarg(tmp_path, arduino, nidaq, clock):
    """Default Arduino channels must work even when device='Arduino' is omitted (B47)."""
    from fakes import Plant

    from pydaq.data_acquisition import DataAcquisition
    from pydaq.open_loop_experiment import OpenLoopExperiment
    from pydaq.signal_generation import SignalGeneration
    from pydaq.system_identification import SystemIdentification

    arduino.plant = Plant(0.8, 0.2, inputs=(9,), delay=1)

    g = DataAcquisition(com="COM1", ts=0.1, session_duration=0.2, save=False, plot_mode="no")
    g.data_acquisition_arduino()
    assert g.channels == ["A0"] and len(g.data["A0"]) == 3

    arduino.sent.clear()
    s = SignalGeneration(data=[5, 0], com="COM1", ts=0.1, plot_mode="no")
    s.signal_generation_arduino()
    assert s.channels == ["D9"] and "9:255" in arduino.sent

    sr = OpenLoopExperiment(
        com="COM1", ts=0.1, session_duration=0.2, step_time=0.0, save=False, plot_mode="no"
    )
    sr.open_loop_experiment_arduino()
    assert sr.channels == ["A0"] and sr.ao_channels == ["D9"] and len(sr.output["A0"]) == 3

    gm = SystemIdentification(
        com="COM1",
        ts=0.1,
        session_duration=2.0,
        save=False,
        plot_mode="no",
        degree=1,
        out_lag=1,
        inp_lag=1,
    )
    gm.system_identification_arduino()
    assert gm.channels == ["A0"] and gm.ao_channels == ["D9"] and gm.final_model is not None

    gm.session_duration = 0
    gm.system_identification_nidaq()  # the same object, now with the other board
    assert gm.channels == ["ai0"] and gm.ao_channels == ["ao0"]


@pytest.mark.parametrize("name", ["pid", "ddc", "lqr"])
def test_default_channels_of_the_controllers(tmp_path, arduino, nidaq, clock, name):
    """Controllers use the default channels of the board they run on and keep the others (B47)."""
    from pydaq.data_driven_control import DataDrivenControl, create_fir_basis
    from pydaq.lqr_control import LQRControl
    from pydaq.pid_control import PIDControl

    if name == "lqr":
        control = LQRControl(ts=0.1, session_duration=0.2, save=False)
        control.A = control.B = control.Q = control.R = [[1.0]]
        method = "lqr_control"
    elif name == "pid":
        control, method = PIDControl(1, 0, 0), "pid_control"
    else:
        control, method = (
            DataDrivenControl(rho=[1.0], beta=create_fir_basis(1)),
            "data_driven_control",
        )

    for board, channels in (
        ("arduino", ["A0", "D9"]),
        ("nidaq", ["ai0", "ao0"]),
        ("arduino", ["A0", "D9"]),
    ):
        getattr(control, f"{method}_{board}")()
        assert control.channels + control.ao_channels == channels
        assert name == "lqr" or getattr(control, f"update_plot_{board}")()

    control.channels, control.ao_channels = ["A2"], ["D5"]
    getattr(control, f"{method}_arduino")()
    assert control.channels + control.ao_channels == ["A2", "D5"]


def test_failed_acquisition_with_end_plot_does_not_open_empty_plot(
    monkeypatch, arduino, nidaq, clock
):
    """Failed acquisitions with plot_mode='end' must not open an empty blocking plot (B55)."""
    import fakes

    from pydaq.data_acquisition import DataAcquisition
    from pydaq.guis.realtime_plot import RealtimePlotWindow
    from pydaq.open_loop_experiment import OpenLoopExperiment

    shown = []
    monkeypatch.setattr(RealtimePlotWindow, "show_blocking", lambda self: shown.append(True))

    arduino.fail_open = True
    g_ard = DataAcquisition(com="COM1", ts=0.1, session_duration=0.2, save=False, plot_mode="end")
    with pytest.warns(UserWarning):
        g_ard.data_acquisition_arduino()
    assert not shown

    sr_ard = OpenLoopExperiment(
        com="COM1", ts=0.1, session_duration=0.2, save=False, plot_mode="end"
    )
    with pytest.warns(UserWarning):
        sr_ard.open_loop_experiment_arduino()
    assert not shown

    monkeypatch.setattr(
        fakes.FakeTask, "read", lambda *a, **k: (_ for _ in ()).throw(OSError("unplugged"))
    )
    g_ni = DataAcquisition(
        channels=["ai0"], ts=0.1, session_duration=0.2, save=False, plot_mode="end"
    )
    with pytest.warns(UserWarning):
        g_ni.data_acquisition_nidaq()
    assert not shown


def test_arduino_parse_error_keeps_sampling_schedule_aligned(arduino, clock):
    """A dropped frame must still pace to (k + 1) * ts so later samples do not overrun (B54)."""
    import warnings

    from fakes import Plant

    from pydaq.data_acquisition import DataAcquisition
    from pydaq.open_loop_experiment import OpenLoopExperiment
    from pydaq.system_identification import SystemIdentification

    arduino.plant = Plant(0.8, 0.2, inputs=(9,), delay=1)

    arduino.bad = {4: b"bad\r\n"}
    g = DataAcquisition(com="COM1", ts=0.1, session_duration=0.4, save=False, plot_mode="no")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        g.data_acquisition_arduino()
    assert not any("CANNOT trust" in str(w.message) for w in caught)
    assert g.time_var["A0"][-1] == pytest.approx(0.4, abs=0.02)

    arduino.bad = {4: b"bad\r\n"}
    sr = OpenLoopExperiment(com="COM1", ts=0.1, session_duration=0.4, save=False, plot_mode="no")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        sr.open_loop_experiment_arduino()
    assert not any("CANNOT trust" in str(w.message) for w in caught)
    assert sr.time_var["A0"][-1] == pytest.approx(0.4, abs=0.02)

    arduino.bad = {4: b"bad\r\n"}
    gm = SystemIdentification(
        com="COM1",
        ts=0.1,
        session_duration=2.0,
        start_save_time=0,
        save=False,
        plot_mode="no",
        degree=1,
        out_lag=1,
        inp_lag=1,
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        gm.system_identification_arduino()
    assert not any("CANNOT trust" in str(w.message) for w in caught)
    assert gm.time_var[-1] == pytest.approx(2.0, abs=0.02)


def test_measured_adc_times_with_jitter_and_loss(get_arduino, arduino, load):
    data = get_arduino
    data.ts, data.session_duration = 0.0010004, 0.0031
    data.channels = ["A2", "A0"]
    arduino.lost = [2]
    arduino.jitter = {1: 8, 3: 12}
    with pytest.warns(UserWarning, match="dropped"):
        data.data_acquisition_arduino([0.5, 0.5])
    np.testing.assert_array_equal(
        load("time.dat"), [[0.000060, 0], [0.001068, 0.001008], [0.003072, 0.003012]]
    )
    assert not data.timing.valid and not any(data.data_filtered.values())


@pytest.mark.parametrize("coefficients", [None, [0.5, 0.5], ([0.5], [1.0, -0.5])])
def test_ni_actual_rate_and_scan_positions(get_nidaq, monkeypatch, tmp_path, coefficients):
    import json

    import fakes

    monkeypatch.setattr(fakes._FakeTiming, "samp_clk_rate", 9.876543, raising=False)
    obj = get_nidaq(["ai1", "ai0"], save=True)
    obj.data_acquisition_nidaq(coefficients)
    expected = np.arange(11) / 9.876543
    from pathlib import Path

    folder = Path(obj.path)
    np.testing.assert_allclose(obj.time_var["ai1"], expected, rtol=1e-14)
    np.testing.assert_allclose(
        np.loadtxt(folder / "time.dat"), np.column_stack([expected] * 2), atol=1e-12, rtol=0
    )
    meta = json.loads((folder / "timing.json").read_text())
    assert meta["valid"] and meta["rate_hz"] == 9.876543 and meta["requested_s"] == 0.1


def test_ni_gap_retains_positions_and_invalidates_filter(get_nidaq, monkeypatch, tmp_path):
    import json
    from pathlib import Path

    import fakes

    positions = iter([1, 2, 5, 6, 7, 8, 9, 10, 11, 12, 13])
    monkeypatch.setattr(
        fakes.FakeTask, "curr_read_pos", property(lambda task: next(positions)), raising=False
    )
    obj = get_nidaq(["ai0"], save=True)
    obj.data_acquisition_nidaq([0.5, 0.5])
    folder = Path(obj.path)
    assert obj.time_var["ai0"][2] == pytest.approx(0.4)
    meta = json.loads((folder / "timing.json").read_text())
    assert meta["dropped"] == 2 and not meta["valid"]
    assert not (folder / "data_filtered.dat").exists()


def test_multiplexed_scan_offsets_follow_task_order(get_nidaq, monkeypatch, tmp_path):
    from pathlib import Path

    import fakes

    monkeypatch.setattr(
        fakes.FakeDevice, "ai_simultaneous_sampling_supported", False, raising=False
    )
    monkeypatch.setattr(fakes._FakeTiming, "ai_conv_rate", 50000.0, raising=False)
    obj = get_nidaq(["ai1", "ai0"], save=True, plot_mode="realtime")
    plotted = []
    monkeypatch.setattr(obj, "_update_plot", lambda x, *args, **kwargs: plotted.append(x))
    obj.data_acquisition_nidaq()
    times = np.loadtxt(Path(obj.path) / "time.dat")
    np.testing.assert_allclose(times[:, 1] - times[:, 0], 20e-6)
    np.testing.assert_array_equal(plotted[-1]["ai0"], times[:, 1])


def test_software_read_jitter_preserves_times_and_blocks_filter(
    get_nidaq, monkeypatch, clock, tmp_path
):
    import json
    from pathlib import Path

    import fakes

    monkeypatch.setattr("pydaq.data_acquisition.configure_ai_continuous", lambda *a, **kw: False)
    read = fakes.FakeTask.read

    def delayed(task):
        if clock.now == 0.2:
            clock.now += 0.04
        return read(task)

    monkeypatch.setattr(fakes.FakeTask, "read", delayed)
    obj = get_nidaq(["ai0"], save=True)
    obj.data_acquisition_nidaq([0.5, 0.5])
    folder = Path(obj.path)
    assert obj.time_var["ai0"][2] == pytest.approx(0.24)
    assert not (folder / "data_filtered.dat").exists()
    assert not json.loads((folder / "timing.json").read_text())["regular"]


def test_mega_reads_inputs_above_a5(arduino, clock, tmp_path):
    arduino.board = "MEGA2560,16,70"
    arduino.plant = constant(ch2=1.0, ch12=3.0)
    data = DataAcquisition(
        device="Arduino",
        channels=["A12", "A2"],
        ts=0.1,
        session_duration=1,
        plot_mode="no",
        save=False,
    )
    data.data_acquisition_arduino()
    np.testing.assert_allclose(data.data["A12"], np.full(11, 3.0), atol=5 / 1023)
    np.testing.assert_allclose(data.data["A2"], np.full(11, 1.0), atol=5 / 1023)
    assert "A:2,12" in arduino.sent


def test_older_firmware_cannot_read_a6(arduino, clock):
    arduino.board = "UNO"
    data = DataAcquisition(
        device="Arduino", channels=["A6"], ts=0.1, session_duration=1, plot_mode="no", save=False
    )
    with pytest.warns(UserWarning, match="Upload the current firmware"):
        assert data.data_acquisition_arduino() is False


def test_session_report_reads_real_timing(get_arduino, get_nidaq):
    from pydaq.guis.workbench import session_report

    get_arduino.plot_mode = "no"
    get_arduino.data_acquisition_arduino()
    assert session_report(get_arduino)[1] == "Timing   Valid"
    ni = get_nidaq(["Dev1/ai0"], plot_mode="no")
    ni.data_acquisition_nidaq()
    assert session_report(ni)[1] == "Timing   Valid"


def test_pydaq4_multichannel_uses_perscan_when_supported_to_avoid_half_period_skew(
    arduino, monkeypatch, tmp_path
):
    from pydaq.utils import arduino_blocks

    monkeypatch.setattr(arduino_blocks, "calibrate_clock", lambda port, session, **kw: 1.0)
    monkeypatch.setattr(
        arduino_blocks, "negotiate_link", lambda port, parser, ceiling=2000000: 500000
    )

    def verify_pydaq4(self):
        self.ser.pydaq4 = True
        self.ser.pydaq_version = "PYDAQ4.1"
        return True

    monkeypatch.setattr(DataAcquisition, "_verify_arduino_firmware", verify_pydaq4)

    block_calls = []

    def spy_blocks(self, session, period, buffer, stop_event, filt, filt_buffer):
        block_calls.append((list(self.channels), period))
        self.st_worker = 0.0

    monkeypatch.setattr(DataAcquisition, "_continuous_blocks", spy_blocks)

    multi = DataAcquisition(
        device="Arduino",
        com="COM1",
        channels=["A0", "A1"],
        ts=0.001,
        session_duration=0.003,
        plot_mode="no",
        save=False,
    )
    multi.data_acquisition_arduino()
    assert block_calls == []
    skew = np.asarray(multi.time_var["A1"]) - np.asarray(multi.time_var["A0"])
    assert np.all(skew > 0) and np.all(skew < 0.0002)

    single = DataAcquisition(
        device="Arduino",
        com="COM1",
        channels=["A0"],
        ts=0.001,
        session_duration=0.003,
        plot_mode="no",
        save=False,
    )
    single.data_acquisition_arduino()
    assert len(block_calls) == 1 and block_calls[0][0] == ["A0"]


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_repeated_runs_use_sibling_folders(get_arduino, get_nidaq, board, tmp_path):
    obj = get_arduino if board == "arduino" else get_nidaq(["ai0"])
    getattr(obj, f"data_acquisition_{board}")()
    first = obj.saved_path
    getattr(obj, f"data_acquisition_{board}")()
    assert first != obj.saved_path and first.parent == obj.saved_path.parent == tmp_path
    assert all((folder / "time.dat").is_file() for folder in (first, obj.saved_path))


def test_failed_data_write_is_reported_until_next_run(get_nidaq, monkeypatch, capsys):
    from pydaq.guis.workbench import session_report

    data = get_nidaq(["ai0"])
    real_open = open

    def fail_data(path, *args, **kwargs):
        if str(path).endswith("data.dat"):
            raise OSError("disk full")
        return real_open(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr("pydaq.utils.base.open", fail_data, raising=False)
        with pytest.warns(UserWarning, match="disk full"):
            assert data.data_acquisition_nidaq()
    report = "\n".join(session_report(data))
    assert "Save incomplete" in report and "data.dat" in report and "disk full" in report
    assert "Saved to" not in report and "Data saved" not in capsys.readouterr().out
    assert data.data_acquisition_nidaq()
    assert session_report(data)[0] == f"Saved to {data.saved_path}"
