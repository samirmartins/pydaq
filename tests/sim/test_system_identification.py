import fakes
import numpy as np
import pytest
from fakes import Plant, constant

from pydaq import system_identification
from pydaq.system_identification import SystemIdentification
from pydaq.utils.signals import Signal

A, B = 0.5, 0.3


@pytest.fixture
def model(tmp_path, arduino, nidaq, clock):
    def make(board, **kwargs):
        # input.dat holds the command in force at each scan, which already drives that scan (RC on a Mega).
        if board == "arduino":
            arduino.plant = Plant(A, B, inputs=(9,))
            names = dict(ai_channels=["A0"], ao_channels=["D9"])
        else:
            nidaq.plant = Plant(A, B, inputs=(0,))
            names = dict(ai_channels=["ai0"], ao_channels=["ao0"])
        options = dict(
            ts=0.1,
            session_duration=20,
            degree=1,
            out_lag=2,
            inp_lag=2,
            num_info_values=4,
            start_save_time=0,
            ext_lsq=False,
        )
        obj = SystemIdentification(**{**names, **options, **kwargs})
        obj.path = str(tmp_path)
        return obj

    return make


def run(obj, board):
    getattr(obj, f"system_identification_{board}")()


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_repeated_identification_preserves_previous_run(model, board, tmp_path):
    obj = model(board, save=True)
    run(obj, board)
    first = obj.saved_path
    original = {p.name: p.read_bytes() for p in first.iterdir() if p.is_file()}
    obj.session_duration = 10
    run(obj, board)
    second = obj.saved_path
    assert first != second and first.parent == second.parent == tmp_path
    assert (second / "time.dat").read_bytes() != original["time.dat"]
    for name, data in original.items():
        assert (first / name).read_bytes() == data


def parameters(obj):
    return dict(zip((int(c[0]) for c in obj.final_model), obj.theta.ravel()))


@pytest.mark.parametrize("mode", ["no", "realtime", "end"])
@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_identifies_the_plant(model, load, board, mode):
    obj = model(board, plot_mode=mode)
    run(obj, board)
    theta = parameters(obj)
    assert theta[1001] == pytest.approx(A, abs=0.02) and theta[2001] == pytest.approx(B, abs=0.02)
    assert obj.n_terms >= 2 and obj.acquired_model is not None
    length = 200 if board == "arduino" else 201
    assert len(load("input.dat")) == len(load("output.dat")) == len(load("time.dat")) == length
    if mode != "no":
        _assert_excitation_plot(obj, load)
        assert obj.ax.getAxis("right").isVisible() == (board == "arduino")


def _assert_excitation_plot(obj, load):
    saved_input = load("input.dat")
    saved_time = load("time.dat")
    changes = np.flatnonzero(np.diff(saved_input)) + 1
    plot = obj.fig.plot_widget
    excitation = plot.curve("y2:single")
    x, u = excitation.getOriginalDataset()
    edges = np.flatnonzero(np.diff(u)) + 1
    assert excitation.opts["stepMode"] == "right"
    write_edges = load("input_time.dat")[changes]
    expected_edges = saved_time[
        np.clip(np.searchsorted(saved_time, write_edges, side="right") - 1, 0, saved_time.size - 1)
    ]
    np.testing.assert_allclose(x[edges][-len(changes) :], expected_edges)
    np.testing.assert_allclose(u[edges][-len(changes) :], saved_input[changes])
    np.testing.assert_allclose(plot.curve("y1:single").getOriginalDataset()[0], saved_time)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("degree", [1, 2])
def test_default_frols_matches_the_reference_fit_on_recorded_data(
    model, board, degree, arduino, nidaq, load, monkeypatch
):
    from sysidentpy.basis_function import Polynomial
    from sysidentpy.metrics import root_relative_squared_error
    from sysidentpy.model_structure_selection import FROLS
    from sysidentpy.parameter_estimation import LeastSquares

    obj = model(board, degree=degree)
    if degree == 2:

        class NonlinearPlant(Plant):
            def latch(self, volts):
                super().latch({pin: 0.12 * u + 0.03 * u**2 for pin, u in volts.items()})

        device, pin = (arduino, 9) if board == "arduino" else (nidaq, 0)
        device.plant = NonlinearPlant(A, 1, inputs=(pin,))
        obj.excitation_kind = "aprbs"
        obj.excitation_parameters = dict(
            low=0.5, high=4.5, base=2.5, min_hold=0.1, max_hold=0.4, seed=19
        )

    plotted = {}
    monkeypatch.setattr(
        system_identification,
        "plot_combined_results_with_metrics",
        lambda **data: plotted.update(data),
    )
    run(obj, board)
    assert obj.identification_error is None

    u, y = load("input.dat"), load("output.dat")
    assert len(u) == len(y) == len(load("time.dat"))
    if board == "arduino":
        u, y = u[1:], y[:-1]
    u, y = u.reshape(-1, 1), y.reshape(-1, 1)
    split = int(np.floor(len(u) * 0.7))
    reference = FROLS(
        order_selection=True,
        n_info_values=4,
        ylag=[1, 2],
        xlag=[1, 2],
        info_criteria="aic",
        estimator=LeastSquares(),
        basis_function=Polynomial(degree=degree),
    )
    reference.fit(X=u[:split], y=y[:split])
    expected = reference.predict(X=u[split:], y=y[split:])

    fitted = obj.acquired_model
    assert type(fitted) is FROLS and fitted.info_criteria == "aic"
    assert type(fitted.basis_function) is Polynomial and fitted.basis_function.degree == degree
    assert type(fitted.estimator) is LeastSquares and not fitted.estimator.unbiased
    np.testing.assert_array_equal(fitted.final_model, reference.final_model)
    np.testing.assert_allclose(fitted.theta, reference.theta, atol=1e-8)
    measured = y[split + reference.max_lag :]
    np.testing.assert_allclose(plotted["y"], measured, atol=1e-8)
    np.testing.assert_allclose(plotted["yhat"], expected[reference.max_lag :], atol=1e-8)
    assert root_relative_squared_error(measured, plotted["yhat"]) < 0.05


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_excitation_is_the_prbs(model, arduino, nidaq, board):
    obj = model(board, save=False, ao_max=4)
    run(obj, board)
    prbs = Signal(obj.prbs_bits, obj.prbs_seed, obj.var_tb).prbs_final(201, 4)
    if board == "arduino":
        # One scheduled change per PRBS transition, and the output is turned off at the end
        duty = [int(v / 5 * 255) for v in prbs]
        changes = [k for k in range(201) if k == 0 or duty[k] != duty[k - 1]]
        assert [m for m in arduino.sent if m.startswith("Q:")] == [
            f"Q:{k},9:{duty[k]}" for k in changes
        ]
        assert arduino.sent[-1] == "9:0"
        np.testing.assert_allclose(obj.inp_read, prbs)
    else:
        np.testing.assert_allclose(nidaq.written[0], prbs)
        assert nidaq.written[-1] == 0.0


@pytest.mark.parametrize(
    "ext_lsq, estimator, used",
    [
        (True, None, "LeastSquares"),
        (False, "x", "LeastSquares"),
        (False, "RidgeRegression", "RidgeRegression"),
        (True, "RecursiveLeastSquares", "RecursiveLeastSquares"),
    ],
)
def test_estimator_choice(model, ext_lsq, estimator, used):
    obj = model("nidaq", ext_lsq=ext_lsq, estimator=estimator)
    run(obj, "nidaq")
    assert type(obj.estimator).__name__ == used and obj.estimator.unbiased is ext_lsq


def test_validation_split(model, monkeypatch):
    seen = {}
    real = system_identification.FROLS.fit

    def fit(self, *, X, y):
        seen["train"] = len(X)
        return real(self, X=X, y=y)

    monkeypatch.setattr(system_identification.FROLS, "fit", fit)
    obj = model("nidaq", perc_value=50, start_save_time=2)
    run(obj, "nidaq")
    assert seen["train"] == 100 - 20  # half of 201 samples, minus 2 s of warm-up


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_refits_the_aligned_record_without_another_acquisition(model, board, load, monkeypatch):
    from sysidentpy.parameter_estimation import LeastSquares

    obj = model(board, start_save_time=1)
    run(obj, board)
    original = obj.acquired_model
    record = obj.identification_record
    u, y, t = load("input.dat"), load("output.dat"), load("time.dat")
    if board == "arduino":
        u, y, t = u[1:], y[:-1], t[:-1]
    np.testing.assert_allclose(record.command, u)
    np.testing.assert_allclose(record.response, y)
    np.testing.assert_allclose(record.time, t)
    assert not any(data.flags.writeable for data in (record.command, record.response, record.time))
    assert (record.start, record.split, record.end) == (
        np.searchsorted(t, 1),
        int(len(t) * 0.7),
        len(t),
    )

    monkeypatch.setattr(
        obj, "_orchestrate_acquisition", lambda *args: pytest.fail("refit collected data")
    )
    fitted = obj._fit_record(record, LeastSquares())
    assert obj.acquired_model is original and fitted.model is not original
    np.testing.assert_array_equal(fitted.model.final_model, original.final_model)
    np.testing.assert_allclose(fitted.model.theta, original.theta)
    assert fitted.prediction.shape == (record.end - record.split, 1)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_compare_models_reuses_the_record_and_the_same_prediction_start(
    model, board, arduino, nidaq, qtbot, monkeypatch, errors
):
    from pydaq.guis.realtime_plot import get_open_plot_windows
    from pydaq.guis.system_identification_settings_widget import SysIdentConfig_W

    experiment = model(board, out_lag=1, inp_lag=1)
    run(experiment, board)
    window, original = experiment.results_window, experiment.acquired_model
    record = experiment.identification_record
    samples = record.response.copy()
    traffic = len(arduino.sent), len(nidaq.tasks)
    candidates = iter(("cancel", "invalid", "fit"))

    def configure(dialog):
        action = next(candidates)
        assert not dialog.ui.perc_data_val_in.isEnabled()
        if action == "cancel":
            return 0
        dialog.ui.inp_lag_sysid_in.setValue(100 if action == "invalid" else 3)
        dialog.criterion.setCurrentIndex(dialog.criterion.findData("bic"))
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(SysIdentConfig_W, "exec", configure)
    before = get_open_plot_windows()
    window.compare_button.click()
    assert not errors and get_open_plot_windows() == before
    window.compare_button.click()
    assert "maximum lag" in errors[-1] and get_open_plot_windows() == before
    window.compare_button.click()
    [comparison] = [win for win in get_open_plot_windows() if win not in before]
    qtbot.addWidget(comparison)
    assert comparison.table.rowCount() == 2
    assert (
        "AIC" in comparison.table.item(0, 0).text() and "BIC" in comparison.table.item(1, 0).text()
    )
    time, measured = comparison.plot.curve("measured").getData()
    np.testing.assert_allclose(time, record.time[record.split + 3 : record.end])
    np.testing.assert_allclose(measured, record.response[record.split + 3 : record.end])
    x = record.command[record.split + 2 : record.end].reshape(-1, 1)
    y = record.response[record.split + 2 : record.end].reshape(-1, 1)
    np.testing.assert_allclose(
        comparison.plot.curve("original").getData()[1], original.predict(X=x, y=y).ravel()[1:]
    )
    assert experiment.acquired_model is original and experiment.identification_record is record
    np.testing.assert_array_equal(record.response, samples)
    assert (len(arduino.sent), len(nidaq.tasks)) == traffic


def test_compare_models_accepts_a_saved_syspy_model(model, qtbot, tmp_path, monkeypatch, errors):
    from PySide6.QtWidgets import QFileDialog
    from sysidentpy.basis_function import Polynomial
    from sysidentpy.model_structure_selection import FROLS
    from sysidentpy.utils.save_load import save_model

    from pydaq.guis.realtime_plot import get_open_plot_windows
    from pydaq.guis.system_identification_settings_widget import SysIdentConfig_W

    experiment = model("nidaq", out_lag=1, inp_lag=1)
    run(experiment, "nidaq")
    window = experiment.results_window
    record = experiment.identification_record

    saved = FROLS(ylag=2, xlag=2, basis_function=Polynomial(degree=1), info_criteria="aic")
    saved.fit(X=record.command[: record.split, None], y=record.response[: record.split, None])
    syspy_path = tmp_path / "saved_ref.syspy"
    save_model(model=saved, file_name=str(syspy_path))

    corrupt_path = tmp_path / "corrupt.syspy"
    corrupt_path.write_bytes(b"invalid")
    choices = iter((str(corrupt_path), str(syspy_path)))

    def pick_syspy(dialog):
        selected = next(choices)
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (selected, ""))
        dialog.load_syspy.click()
        return dialog.result()

    monkeypatch.setattr(SysIdentConfig_W, "exec", pick_syspy)
    before = get_open_plot_windows()

    window.compare_button.click()
    assert "Could not load" in errors[-1] and get_open_plot_windows() == before

    window.compare_button.click()
    [comparison] = [win for win in get_open_plot_windows() if win not in before]
    qtbot.addWidget(comparison)
    assert comparison.table.rowCount() == 2
    candidate_label = comparison.table.item(1, 0).text()
    assert "Saved .syspy" in candidate_label and "saved_ref.syspy" in candidate_label
    time, _ = comparison.plot.curve("measured").getData()
    np.testing.assert_allclose(time, record.time[record.split + 2 : record.end])


def test_output_and_input_lags(model, monkeypatch):
    seen = {}
    real = system_identification.FROLS

    def frols(**kwargs):
        seen.update(kwargs)
        return real(**kwargs)

    monkeypatch.setattr(system_identification, "FROLS", frols)
    run(model("nidaq", out_lag=1, inp_lag=3), "nidaq")
    assert seen["ylag"] == [1] and seen["xlag"] == [1, 2, 3]


def test_gui_channel_lists_take_precedence(model, arduino):
    obj = model("arduino", session_duration=20)
    obj.input_channels, obj.output_channels = ["A0"], ["D9"]
    obj.channels, obj.ao_channels = ["A5"], ["D3"]
    run(obj, "arduino")
    assert "S:100000,1" in arduino.sent and any(m.startswith("Q:0,9:") for m in arduino.sent)


@pytest.mark.parametrize("ts", [0.1, 0.001])
def test_bad_frame_is_skipped(model, arduino, monkeypatch, ts):
    obj = model("arduino", ts=ts, session_duration=2)
    if ts == 0.001:
        arduino.pydaq4 = True
        arduino.tick_us = 1.0
        monkeypatch.setattr(obj, "_verify_arduino_firmware", lambda: True)
        monkeypatch.setattr("pydaq.utils.arduino_blocks.negotiate_link", lambda *_: 1_000_000)
    build = arduino._make_v2_frame

    def corrupt(mask):
        frame = bytearray(build(mask))
        if arduino._seq == 10:
            frame[-1] ^= 0xFF
        return frame

    arduino._make_v2_frame = corrupt
    with pytest.warns(UserWarning, match="checksum"):
        run(obj, "arduino")
    assert obj.acquired_model is None and "skipped" in obj.identification_error
    assert len(obj.time_var) == obj.cycles - 1
    assert obj.time_var[-1] == pytest.approx(obj.session_duration)


@pytest.mark.parametrize("failure", ["wrong firmware", "busy port", "unplugged", "estimator"])
def test_failed_acquisition_does_not_raise(model, arduino, nidaq, monkeypatch, load, failure):
    board = "nidaq" if failure == "unplugged" else "arduino"
    obj = model(board)
    arduino.frame = b"hello\n" if failure == "wrong firmware" else None
    arduino.fail_open = failure == "busy port"
    if failure == "unplugged":
        nidaq.ao_hw_timed = False
        reads = iter([1.0] * 5)  # the board answers five times and is unplugged
        monkeypatch.setattr(fakes.FakeTask, "read", lambda self, *a, **k: next(reads))
    if failure == "estimator":
        monkeypatch.setattr(system_identification.FROLS, "fit", lambda *a, **k: 1 / 0)
    with pytest.warns(UserWarning):
        run(obj, board)
    reason = {
        "unplugged": "sample record is incomplete",
        "estimator": "division by zero",
        "wrong firmware": "Firmware not detected",
        "busy port": "port busy",
    }[failure]
    assert obj.final_model is None and reason in obj.identification_error
    if failure in ("unplugged", "estimator"):  # what was collected is still saved
        assert len(load("output.dat")) == (5 if failure == "unplugged" else 200)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_closing_the_plot_stops_acquisition(model, monkeypatch, board, wait_for_close):
    obj = model(board, session_duration=1000, plot_mode="realtime", save=False)
    monkeypatch.setattr(obj, "_update_plot", lambda *a, **k: obj._on_plot_close(None))
    run(obj, board)
    assert obj.plot_closed_by_user and len(obj.time_var) < 10001


def test_nidaq_without_driver(model, no_nidaq, errors, nidaq):
    run(model("nidaq"), "nidaq")
    assert errors and not nidaq.tasks


def test_default_channels():
    assert SystemIdentification(device="Arduino").channels == ["A0"]
    assert SystemIdentification().ao_channels == ["ao0"]


def test_prbs_uses_ao_min(model, nidaq):
    """PRBS excitation must oscillate between ao_min and ao_max, never 0 when ao_min > 0 (B51)."""
    obj = model("nidaq", ao_min=1.0, ao_max=4.0)
    run(obj, "nidaq")
    assert set(np.asarray(nidaq.written[0]).tolist()) == {1.0, 4.0}


@pytest.mark.parametrize("fault", [None, "deadline", "irregular"])
def test_nidaq_usb6008_fallback_identifies_plant(model, nidaq, clock, monkeypatch, load, fault):
    nidaq.ao_hw_timed = False
    obj = model(
        "nidaq",
        plot_mode="no" if fault else "realtime",
        ao_min=0.5,
        inp_lag=1,
        out_lag=1,
        num_info_values=2,
    )
    plant = nidaq.plant
    read = fakes.FakeTask.read
    write = fakes.FakeTask.write

    def advance(volts):
        plant.x[:] = A * plant.x + B * volts.get(0, 0)

    def read_with_delay(task, *args, **kwargs):
        clock.now += 0.016 if fault == "irregular" and len(nidaq.written) == 3 else 0.001
        return read(task, *args, **kwargs)

    def write_with_delay(task, value, **kwargs):
        # The initial level is set before the sampling loop begins.
        clock.now += (
            0.12
            if not nidaq.written or (fault == "deadline" and len(nidaq.written) == 3)
            else 0.002
        )
        return write(task, value, **kwargs)

    monkeypatch.setattr(plant, "latch", advance)
    monkeypatch.setattr(fakes.FakeTask, "read", read_with_delay)
    monkeypatch.setattr(fakes.FakeTask, "write", write_with_delay)
    run(obj, "nidaq")
    reads, writes = load("time.dat"), load("input_time.dat")
    assert reads[0] == pytest.approx(0.001)
    assert np.all(writes > reads)
    if fault:
        assert obj.acquired_model is None
        assert fault in obj.identification_error
        return
    assert np.all(writes[:-1] < reads[1:])
    _assert_excitation_plot(obj, load)
    np.testing.assert_allclose(
        load("output.dat")[1:], A * load("output.dat")[:-1] + B * load("input.dat")[:-1], atol=1e-6
    )
    theta = parameters(obj)
    assert theta[1001] == pytest.approx(A, abs=0.02) and theta[2001] == pytest.approx(B, abs=0.02)


def test_custom_estimator_is_not_overwritten_when_ext_lsq_true(model):
    """Passing a custom estimator with ext_lsq=True must preserve it instead of replacing with LeastSquares (B52)."""
    from sysidentpy.parameter_estimation import RidgeRegression

    custom = RidgeRegression()
    obj = model("nidaq", ext_lsq=True, estimator=custom)
    run(obj, "nidaq")
    assert obj.estimator is custom


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_data_is_saved_before_the_final_plot(monkeypatch, model, tmp_path, board):
    """The final plot blocks, so closing the program there must not lose the experiment."""
    from pathlib import Path

    obj = model(board, plot_mode="end")
    saved = []
    monkeypatch.setattr(
        obj, "_show_final_plot", lambda: saved.append((Path(obj.path) / "output.dat").is_file())
    )
    run(obj, board)
    assert saved == [True]


def test_prbs_limits_uart_bursts_and_keeps_commands_whole(model, arduino, monkeypatch):
    bursts = []
    write = arduino.write

    def capture(data):
        if data.startswith(b"Q:"):
            bursts.append(data)
        write(data)

    monkeypatch.setattr(arduino, "write", capture)
    obj = model("arduino", var_tb=1, session_duration=4, ts=0.003, save=False)
    monkeypatch.setattr(obj, "_try_identify", lambda *args: None)
    run(obj, "arduino")
    assert bursts and all(len(batch) <= 48 and batch.endswith(b"\n") for batch in bursts)
    assert obj.timing.valid


def test_arduino_identification_preserves_the_worker_error(model, monkeypatch):
    obj = model("arduino", ts=0.003, plot_mode="realtime")

    def reject(*args, **kwargs):
        raise ValueError("Period rejected by the selected board.")

    monkeypatch.setattr(obj, "_board_time", reject)
    with pytest.warns(UserWarning, match="Period rejected"):
        run(obj, "arduino")
    assert obj.identification_error == "Period rejected by the selected board."
    assert obj.acquired_model is None
    assert not obj.fig.isVisible()


@pytest.mark.parametrize("period", [0.00001, 0.0001])
def test_reject_prbs_below_adc_floor_before_opening_port(model, arduino, period):
    with pytest.raises(ValueError, match="too short"):
        model("arduino", ts=period).system_identification_arduino()
    assert not arduino.sent


@pytest.mark.parametrize(
    "baud,ts,profile,divider",
    [
        (1_000_000, 0.001, "precision", 7),
        (2_000_000, 0.0015, "performance", 4),
        (2_000_000, 0.002, "precision", 7),
        (500_000, 0.001, "precision", 7),
        (500_000, 0.003, "precision", 7),
        (None, 0.001, "performance", 4),
    ],
)
def test_prbs_uses_confirmed_transport_limits(
    model, arduino, monkeypatch, load, baud, ts, profile, divider
):
    arduino.board = "LEONARDO,12,30" if baud is None else "MEGA2560,16,70"
    arduino.pydaq4 = True
    arduino.tick_us = 1.01
    obj = model("arduino", ts=ts, var_tb=1, plot_mode="no", session_duration=3, adc_profile=profile)
    monkeypatch.setattr(obj, "_verify_arduino_firmware", lambda: True)
    monkeypatch.setattr("pydaq.utils.arduino_blocks.negotiate_link", lambda *_: baud)
    if baud == 500_000 and ts < 0.003:
        with pytest.warns(UserWarning, match="using 500000 baud"):
            run(obj, "arduino")
        assert "use ts >= 0.003 s" in obj.identification_error
        assert not any(cmd.startswith(("S:", "Q:")) for cmd in arduino.sent)
        assert not arduino.is_open
        return
    run(obj, "arduino")
    timing = obj.timing
    assert timing.complete and timing.valid and timing.confirmed
    assert f"S:{round(ts * 1e6 / timing.tick_us)},1,{divider}" in arduino.sent
    assert timing.parser.profile == profile
    assert len(timing.events) > 100
    stamps = load("time.dat")
    assert np.median(np.diff(stamps)) == pytest.approx(timing.period * timing.tick_us * 1e-6)


def test_legacy_firmware_cannot_start_prbs_in_performance_mode(model, arduino):
    obj = model("arduino", adc_profile="performance")
    with pytest.warns(UserWarning, match="Upload PYDAQ4"):
        run(obj, "arduino")
    assert "Upload PYDAQ4" in obj.identification_error
    assert not any(command.startswith(("S:", "Q:")) for command in arduino.sent)


def test_ni_prbs_gap_blocks_identification(model, tmp_path, monkeypatch):
    import json

    positions = iter([1, 2, 4])
    monkeypatch.setattr(fakes.FakeTask, "curr_read_pos", property(lambda task: next(positions)))
    obj = model("nidaq")
    monkeypatch.setattr(obj, "_try_identify", lambda *args: pytest.fail("invalid identification"))
    from pathlib import Path

    run(obj, "nidaq")
    assert not json.loads((Path(obj.path) / "timing.json").read_text())["valid"]
    assert obj.identification_error


def test_arduino_excitation_reports_failed_output_release_before_fitting(
    model, monkeypatch, arduino, tmp_path
):
    from pathlib import Path

    original = arduino.write

    def failed_release(message):
        if message == b"9:0\n":
            raise OSError("lost connection")
        return original(message)

    monkeypatch.setattr(arduino, "write", failed_release)
    obj = model("arduino", ts=0.04, session_duration=8)
    obj.excitation_kind = "chirp"
    obj.excitation_parameters = dict(
        start=0.8, end=8, sweep="linear", duration=1.6, amplitude=2, bias=2.5
    )
    run(obj, "arduino")
    assert "safe Arduino output" in (obj.identification_error or "")
    assert obj.acquired_model is None and not arduino.is_open
    assert (Path(obj.path) / "excitation.dat").exists()


def test_ni_excitation_reports_failed_output_release_before_fitting(model, monkeypatch, tmp_path):
    import json
    from pathlib import Path

    original = system_identification.release_ao

    def failed_release(*args):
        original(*args)
        return False

    monkeypatch.setattr(system_identification, "release_ao", failed_release)
    obj = model("nidaq", ts=0.04, session_duration=8)
    obj.excitation_kind = "chirp"
    obj.excitation_parameters = dict(
        start=0.8, end=8, sweep="linear", duration=1.6, amplitude=2, bias=2.5
    )
    run(obj, "nidaq")
    folder = Path(obj.path)
    assert "safe NI-DAQ output" in (obj.identification_error or "")
    assert obj.acquired_model is None
    assert [f.name for f in folder.glob("*.json")] == ["timing.json"]
    timing = json.loads((folder / "timing.json").read_text(encoding="utf-8"))
    assert not timing["valid"]
    assert (folder / "excitation.dat").exists()
    assert not timing["excitation"]["valid"]


def test_ni_software_prbs_uses_on_demand_input(model, nidaq, tmp_path):
    from pathlib import Path

    nidaq.ao_hw_timed = False
    obj = model("nidaq")
    run(obj, "nidaq")
    folder = Path(obj.path)
    assert not any(t.timing.configured for t in nidaq.tasks if t.ai_channels.names)
    assert np.all(np.loadtxt(folder / "input_time.dat") >= np.loadtxt(folder / "time.dat"))
    period, source = obj._model_sampling
    assert period == pytest.approx(np.median(np.diff(obj.time_var)))
    assert source == "estimated from host timestamps"


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_identification_opens_one_results_window(model, monkeypatch, board, tmp_path):
    from PySide6.QtWidgets import QPushButton

    from pydaq.guis import realtime_plot

    monkeypatch.setattr(
        realtime_plot, "show_equation_window", lambda *a, **k: pytest.fail("second window")
    )
    obj = model(board, plot_mode="no", save=False, ts=0.1000004)
    if board == "nidaq":
        monkeypatch.setattr(fakes._FakeTiming, "samp_clk_rate", property(lambda _: 9.75))
    run(obj, board)
    assert obj.results_window.err_table.rowCount() == obj.n_terms
    assert obj.results_window.warning.isHidden()
    assert any(
        button.text() == "Save model…" and button.isEnabled()
        for button in obj.results_window.findChildren(QPushButton)
    )
    assert not list(tmp_path.glob("*.syspy"))
    period, source = obj._model_sampling
    assert period != obj.ts
    assert period == pytest.approx(0.1 if board == "arduino" else 1 / 9.75)
    assert source == ("Arduino board timer" if board == "arduino" else "DAQmx sample clock")
    assert any("H(s)" in text for text in obj.results_window.equation_texts)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_automatic_prbs_recovers_known_plant_with_complete_periods(
    model, board, arduino, nidaq, tmp_path
):
    import json

    from pydaq.utils.prbs_design import design_prbs
    from pydaq.utils.prbs_step import estimate_step

    pole, gain, period = 0.9, 0.08, 0.04
    tau = -period / np.log(pole)
    time = np.arange(0, 4, period)
    command = (time >= 0.4).astype(float)
    output = gain / (1 - pole) * (-np.expm1(-np.maximum(time - 0.4, 0) / tau))
    step = estimate_step(time, command, output)
    plan = design_prbs(step.tau, step.settling_time, period, 10, periods=2)

    def measure(automatic):
        obj = model(board, ts=period, session_duration=10, prbs_bits=6, var_tb=2)
        plant = Plant(pole, gain, inputs=(9,) if board == "arduino" else (0,))
        if board == "arduino":
            arduino.plant = plant
        else:
            nidaq.plant = plant
        if automatic:
            obj.prbs_design = plan
            obj.prbs_bits, obj.var_tb = plan.bits, plan.samples_per_bit
        run(obj, board)
        assert obj.identification_error is None
        coefficients = parameters(obj)
        return obj, abs(coefficients.get(1001, 0) - pole) + abs(coefficients.get(2001, 0) - gain)

    from pathlib import Path

    auto, auto_error = measure(True)
    extra = 2 if board == "arduino" else 0
    assert auto.cycles == plan.samples + extra
    auto_folder = Path(auto.path)
    assert auto_folder.parent == tmp_path and auto_folder.name.startswith("system_identification_")
    assert [f.name for f in auto_folder.glob("*.json")] == ["timing.json"]
    assert (
        json.loads((auto_folder / "timing.json").read_text())["prbs_design"]["expected_samples"]
        == auto.cycles
    )

    manual, manual_error = measure(False)
    assert auto.cycles <= manual.cycles
    assert auto_error < 0.04 and auto_error <= manual_error + 0.02
    assert (
        json.loads((auto_folder / "timing.json").read_text())["prbs_design"]["mode"] == "automatic"
    )
    manual_folder = Path(manual.path)
    assert manual_folder.parent == tmp_path and manual_folder != auto_folder
    assert (manual_folder / "input.dat").exists()
    assert "prbs_design" not in json.loads((manual_folder / "timing.json").read_text())


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("warmup", [0, 0.4])
def test_fixed_identification_uses_whole_chirp_blocks_after_warmup(model, board, warmup):
    from pydaq.utils.excitation import prepare_excitation

    obj = model(
        board, ts=0.04, session_duration=6, start_save_time=warmup, plot_mode="no", save=False
    )
    obj.excitation_kind = "chirp"
    obj.excitation_parameters = dict(
        start=0.8, end=8, sweep="linear", duration=1.6, amplitude=2, bias=2.5
    )
    run(obj, board)
    record = obj.identification_record
    block = prepare_excitation(
        "chirp",
        0.04,
        1.6,
        obj.excitation_parameters,
        (0, 5),
        pwm="floor" if board == "arduino" else None,
    )
    assert record.end - record.start == 3 * block.block_samples
    np.testing.assert_allclose(record.command[record.start : record.end], np.tile(block.applied, 3))


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_excitation_identifies_the_same_plant_within_a_common_budget(
    model, board, excitation_case, tmp_path, capsys
):
    import json

    kind, settings = excitation_case
    obj = model(
        board,
        ts=0.04,
        session_duration=8,
        ao_min=0.5,
        ao_max=4.5,
        perc_value=30,
        plot_mode="no",
        prbs_bits=5,
        var_tb=2,
        prbs_seed=101,
    )
    obj.excitation_kind = kind
    obj.excitation_parameters = settings
    run(obj, board)
    assert obj.identification_error is None
    assert obj.acquired_model is not None
    rrse = float(capsys.readouterr().out.split("Root relative squared error: ")[-1].splitlines()[0])
    assert rrse < 0.10
    if kind != "prbs":
        from pathlib import Path

        folder = Path(obj.path)
        assert [f.name for f in folder.glob("*.json")] == ["timing.json"]
        metadata = json.loads((folder / "timing.json").read_text())["excitation"]
        time, requested, applied, response = np.loadtxt(folder / "excitation.dat").T
        assert metadata["kind"] == kind and metadata["recorded_samples"] == len(time)
        shift = metadata["command_offset_samples"]
        assert shift == int(board == "arduino")
        np.testing.assert_allclose(applied[shift:], obj.identification_record.command)
        assert len(time) <= 8 / 0.04
        assert np.all((0.5 <= requested) & (requested <= 4.5))
        np.testing.assert_allclose(response, np.loadtxt(folder / "output.dat"))
        tolerance = 5 / 255 if board == "arduino" else 1e-9
        np.testing.assert_allclose(applied, requested, atol=tolerance)
    print(f"BENCH SID {board} {kind} {rrse:.6f}")


@pytest.mark.parametrize("board, clocked", [("arduino", True), ("nidaq", True), ("nidaq", False)])
def test_automatic_prbs_measures_a_step_before_identification(
    model, board, clocked, arduino, nidaq, tmp_path, load, monkeypatch
):
    import json
    import time

    from nidaqmx.constants import AcquisitionType

    device, pin = (arduino, 9) if board == "arduino" else (nidaq, 0)
    obj = model(
        board, ao_min=1, ao_max=4, session_duration=22, out_lag=1, inp_lag=1, automatic_prbs=True
    )
    device.plant = Plant(0.9, 0.08, inputs=(pin,), x0=0.8)
    if board == "nidaq" and clocked:
        monkeypatch.setattr(
            fakes.FakeDevice, "ai_samp_modes", [AcquisitionType.CONTINUOUS], raising=False
        )
        monkeypatch.setattr(fakes.FakeTask, "avail_samp_per_chan", 0, raising=False)
        original_read = fakes.FakeReader.read_one_sample

        def clocked_read(reader, output, timeout=10):
            if reader.task.timing.configured:
                time.sleep(1 / reader.task.timing.rate)
                output[:] = reader.task.read(number_of_samples_per_channel=1, timeout=timeout)
                return
            original_read(reader, output, timeout)

        monkeypatch.setattr(fakes.FakeReader, "read_one_sample", clocked_read)
    from pathlib import Path

    run(obj, board)
    assert obj.identification_error is None
    assert obj.acquired_model is not None
    folder = Path(obj.path)
    assert folder.parent == tmp_path and folder.name.startswith("system_identification_")
    assert [f.name for f in folder.glob("*.json")] == ["timing.json"]
    timing = json.loads((folder / "timing.json").read_text())
    diagnostic = timing["prbs_step"]
    assert diagnostic["status"] == "accepted"
    assert diagnostic["tau"] == pytest.approx(-0.1 / np.log(0.9), rel=0.12)
    assert diagnostic["levels_v"] == [1, 4]
    assert set(load("prbs_step_input.dat")) == {1, 4}
    assert np.count_nonzero(np.diff(load("prbs_step_input.dat"))) == 1
    assert np.count_nonzero(np.diff(load("input.dat"))) > 10
    design = timing["prbs_design"]
    assert design["step"]["source"] == "Automatic step"
    assert obj.prbs_design.periods == 1
    from pydaq.guis.workbench import session_report

    report = "\n".join(session_report(obj))
    plan = obj.prbs_design
    assert f"Automatic PRBS   τ {diagnostic['tau']:.4g} s" in report
    assert f"{plan.bits} bits / {plan.samples_per_bit} samples per bit" in report


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_automatic_prbs_refuses_no_response_and_releases_output(
    model, board, arduino, nidaq, tmp_path
):
    import json

    device = arduino if board == "arduino" else nidaq
    obj = model(board, ao_min=1, ao_max=4, session_duration=10, automatic_prbs=True)
    device.plant = constant(ch0=1)
    from pathlib import Path

    run(obj, board)
    assert "noise" in obj.identification_error
    assert obj.acquired_model is None
    folder = Path(obj.path)
    assert not (folder / "input.dat").exists()
    assert [f.name for f in folder.glob("*.json")] == ["timing.json"]
    assert json.loads((folder / "timing.json").read_text())["prbs_step"]["status"] == "refused"
    if board == "arduino":
        assert len([message for message in arduino.sent if message.startswith("Q:")]) == 2
        assert arduino.sent[-1] == "9:0"
    else:
        assert all(np.ndim(item) == 0 for item in nidaq.written)
        assert nidaq.written[-1] == 1
        assert all(not task.started for task in nidaq.tasks)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_automatic_prbs_reserves_three_periods_for_offline_search(
    model, board, arduino, nidaq, monkeypatch
):
    from pydaq.utils.offline_identification import offline_partition

    obj = model(
        board,
        ao_min=1,
        ao_max=4,
        session_duration=30,
        out_lag=1,
        inp_lag=1,
        automatic_prbs=True,
        save=False,
    )
    device, pin = (arduino, 9) if board == "arduino" else (nidaq, 0)
    device.plant = Plant(0.9, 0.08, inputs=(pin,), x0=0.8)
    obj.offline_search = True

    def search(record, settings, previously_seen):
        assert not previously_seen and obj.acquired_model is None
        partitions = offline_partition(record, (60, 20, 20), lag=1)
        assert sum(partitions.counts) == obj.prbs_design.samples
        assert all(count > 0 for count in partitions.counts)

    monkeypatch.setattr(obj, "_open_offline_search", search)
    run(obj, board)
    assert obj.identification_error is None
    assert obj.prbs_design.periods == 1
    assert obj.identification_record is not None


@pytest.mark.parametrize(
    "field, value, message",
    [
        ("ts", 0.0, "positive period"),
        ("ts", 0.000001, "Arduino sampling"),
        ("var_tb", 0, "positive hold"),
        ("prbs_bits", 23, "planning limit"),
    ],
)
def test_invalid_live_signal_is_refused_before_connecting(model, arduino, field, value, message):
    experiment = model("arduino")
    setattr(experiment, field, value)
    with pytest.raises(ValueError, match=message):
        experiment._live_excitation("arduino")
    assert not arduino.sent


@pytest.mark.parametrize(
    "field, value, reason",
    [
        ("excitation_kind", "chirp", "Select PRBS"),
        ("prbs_seed", None, "integer seed"),
        ("ao_max", 0.001, "distinct step levels"),
        ("session_duration", 1.0, "duration"),
    ],
)
def test_invalid_auto_step_never_drives_the_output(model, arduino, field, value, reason):
    experiment = model("arduino", automatic_prbs=True, save=False)
    setattr(experiment, field, value)
    with pytest.warns(UserWarning, match=reason):
        assert not experiment._automatic_prbs_preflight(0.1, arduino=True)
    assert not arduino.sent and experiment.prbs_design is None


def test_preflight_stops_after_a_cancelled_or_unconfirmed_step(model, monkeypatch):
    experiment = model("arduino", save=False, automatic_prbs=True)
    experiment.show_step_progress = True

    def incomplete(worker, args):
        experiment.timing = None
        experiment.time_var = experiment.out_read = []
        experiment._step_plateau = 0

    monkeypatch.setattr(experiment, "_orchestrate_acquisition", incomplete)
    for closed, reason in [(True, "cancelled"), (False, "unconfirmed")]:
        experiment.plot_closed_by_user = closed
        with pytest.warns(UserWarning, match=reason):
            assert not experiment._automatic_prbs_preflight(0.1, arduino=True)
        assert experiment.plot_mode == "no"
        assert experiment.prbs_design is None


def test_design_invalidated_by_clock_seed_length_or_register_change(model):
    from pydaq.utils.prbs_design import design_prbs

    obj = model("nidaq")
    plan = obj.prbs_design = design_prbs(1.0, 4.0, 0.1, 20)
    with pytest.raises(ValueError, match="clock changed"):
        obj._check_design_clock(0.11)
    obj.prbs_bits = plan.bits + 1
    with pytest.raises(ValueError, match="settings changed"):
        obj._prbs_sample_count(0.1)
    obj.prbs_bits, obj.var_tb = plan.bits, plan.samples_per_bit
    obj.prbs_seed = None
    with pytest.raises(ValueError, match="integer seed"):
        obj._prbs_sample_count(0.1)
    obj.prbs_seed, obj.session_duration = 1, 0.5
    with pytest.raises(ValueError, match="exceed"):
        obj._prbs_sample_count(0.1)


def test_unwritable_experiment_directory_reports_each_failed_export(model, tmp_path):
    obj = model("arduino")
    target = tmp_path / "file"
    target.write_bytes(b"original")
    obj.path = str(target)
    obj.excitation_kind = "ternary"
    obj.excitation_parameters = dict(low=1.0, middle=2.0, high=3.0, hold=0.2, seed=3)
    values = obj._excitation(0.1, arduino=True)
    with pytest.warns(UserWarning, match="excitation recording"), pytest.raises(OSError):
        obj._save_excitation_record(values, values, values, values, 0.1)
    obj.excitation_kind = "prbs"
    from pydaq.utils.prbs_design import design_prbs

    obj.prbs_design = design_prbs(1.0, 4.0, 0.1, 20.0)
    obj.cycles = obj.prbs_design.samples
    obj.prbs_seed = 1
    with pytest.warns(UserWarning, match="Could not save the PRBS design"), pytest.raises(OSError):
        obj._save_prbs_record(obj.cycles)
    obj.prbs_seed = None
    with pytest.warns(UserWarning) as caught:
        obj._automatic_prbs_preflight(0.1, arduino=True)
    assert any("Could not save" in str(w.message) for w in caught)
    assert target.read_bytes() == b"original"


@pytest.mark.parametrize(
    "failure, reason",
    [
        ("clock", "live input and output clocks"),
        ("trigger", "start trigger"),
        ("deadline", "sampling deadline"),
        ("release", "confirm safe"),
        ("software", "at least 1 ms"),
        ("jitter", "irregular"),
        ("changed_rate", "clock changed"),
        ("slow_write", "live sampling deadline"),
    ],
)
def test_live_ni_faults_stop_the_session_and_close_the_tasks(
    model, nidaq, clock, monkeypatch, failure, reason
):
    from pydaq.utils.live_identification import LiveHistory

    obj = model("nidaq", ts=0.04, prbs_bits=3)
    signal = obj._live_excitation("nidaq")
    if failure == "clock":
        monkeypatch.setattr(system_identification, "configure_ai_continuous", lambda *a, **k: False)
    elif failure == "changed_rate":
        from pydaq.utils.prbs_design import design_prbs

        obj.automatic_prbs = True
        obj.prbs_design = design_prbs(1.0, 4.0, 0.05, 20.0)
    elif failure == "trigger":
        monkeypatch.setattr(system_identification.NITiming, "start_pair", lambda *a, **k: None)
    elif failure == "deadline":
        monkeypatch.setattr(
            obj, "_pace_chunks", lambda *a, **k: setattr(obj.ni_timing, "host_overruns", 1)
        )
    elif failure == "release":
        release = system_identification.release_ao

        def unconfirmed(*args):
            release(*args)
            return False

        monkeypatch.setattr(system_identification, "release_ao", unconfirmed)
    else:
        nidaq.ao_hw_timed = False
        if failure == "software":
            signal.period = 0.0005
        elif failure == "slow_write":
            write = fakes.FakeTask.write

            def delayed_write(task, value, **kwargs):
                clock.now += 0.1
                return write(task, value, **kwargs)

            monkeypatch.setattr(fakes.FakeTask, "write", delayed_write)
        else:
            monkeypatch.setattr(system_identification, "precise_sleep_until", lambda *a, **k: None)

    with LiveHistory() as history:

        def update(session):
            if history.count >= 5:
                session.request_stop()

        obj._run_live_acquisition("nidaq", signal, history, update)
    if failure in {"clock", "trigger"}:
        assert obj.identification_error is None and history.count >= 5
        assert obj.ni_timing.rate_hz is None and obj.ni_timing.paired
        assert reason in obj.ni_timing.fallback_reason
    else:
        assert reason in obj.identification_error
    assert not obj.acquisition_running and obj._session is None
    assert all(not task.started for task in nidaq.tasks)


def test_arduino_rejects_invalid_timer_and_quantized_design_before_writing(model, arduino):
    from pydaq.utils.prbs_design import design_prbs

    obj = model("arduino", ts=np.inf, save=False)
    with pytest.raises(ValueError, match="timer range"):
        obj.system_identification_arduino()
    obj.ts = 0.1
    plan = obj.prbs_design = design_prbs(1.0, 4.0, 0.1, 20.0)
    obj.prbs_bits, obj.var_tb, obj.prbs_seed = plan.bits, plan.samples_per_bit, 1
    obj.ao_min, obj.ao_max = 1.0, 1.001
    with pytest.raises(ValueError, match="distinct Arduino PWM"):
        obj.system_identification_arduino()
    assert not arduino.sent


def test_fixed_offline_search_exposes_the_selected_model_and_clears_it_if_cancelled(
    model, monkeypatch
):
    from types import SimpleNamespace

    obj = model("nidaq", save=False)
    obj.offline_search = True
    obj.time_var = np.arange(200) * 0.1
    u = np.sin(obj.time_var)
    y = obj.out_read = 0.2 * u
    winner = SimpleNamespace(final_model=[[2001]], theta=[[0.2]], n_terms=1)
    results = iter([SimpleNamespace(ranked=[SimpleNamespace(model=winner)]), None])

    def search(record, settings, exploratory):
        assert not exploratory and record is obj.identification_record
        np.testing.assert_allclose(record.response, y)
        return next(results)

    monkeypatch.setattr(obj, "_open_offline_search", search)
    obj._identify(u, y)
    assert obj.acquired_model is winner
    assert (obj.final_model, obj.theta, obj.n_terms) == ([[2001]], [[0.2]], 1)
    obj._identify(u, y)
    assert obj.acquired_model is obj.final_model is obj.theta is obj.n_terms is None


@pytest.mark.parametrize("phase", ["step", "static"])
@pytest.mark.parametrize("fault", ["delayed", "release"])
def test_ni_preliminary_measurements_report_deadlines_and_unconfirmed_release(
    model, nidaq, clock, monkeypatch, phase, fault
):
    import threading
    from types import SimpleNamespace

    from pydaq.utils.static_identification import StaticSweepSettings
    from pydaq.utils.streaming import GrowableChannelBuffer

    obj = model("nidaq", save=False)
    stop = threading.Event()
    buf = GrowableChannelBuffer(["inp", "out"])
    obj.cycles = 2
    obj._step_probe = SimpleNamespace(window=1, baseline_ready=lambda x: False)
    sweep = StaticSweepSettings(points=5).plan(obj.ts, arduino=False)

    def read():
        if fault == "release":
            stop.set()
        else:
            clock.now += 2 * obj.ts
        return [0.5]

    io = SimpleNamespace(
        hardware=False, read_time=0.0, write_time=0.001, read=read, write=lambda v: None
    )
    monkeypatch.setattr(system_identification, "SingleSampleIO", lambda *a, **kw: io)
    release = system_identification.release_ao

    def finish(*args):
        assert release(*args)
        return fault != "release"

    monkeypatch.setattr(system_identification, "release_ao", finish)

    def run_phase():
        if phase == "static":
            obj._static_worker_nidaq(buf, stop, sweep)
        else:
            obj._step_worker_nidaq(buf, stop)

    if fault == "release":
        run_phase()
        assert "confirm safe NI-DAQ output" in obj.identification_error
    else:
        with pytest.raises(ValueError, match="deadline"):
            run_phase()
    assert nidaq.written[-1] == 0 and all(not task.started for task in nidaq.tasks)


@pytest.mark.parametrize("period,error", [(0.0005, "at least 1 ms"), (0.01, "irregular")])
def test_static_fallback_rejects_unreliable_ni_timing(model, monkeypatch, nidaq, period, error):
    import threading
    from types import SimpleNamespace

    from pydaq.utils.static_identification import StaticSweepSettings
    from pydaq.utils.streaming import GrowableChannelBuffer

    obj = model("nidaq", ts=period)
    sweep = StaticSweepSettings(points=5).plan(period, arduino=False)
    io = SimpleNamespace(
        hardware=False, read_time=0.0, write_time=0.001, read=lambda: [0.5], write=lambda v: None
    )
    monkeypatch.setattr(system_identification, "SingleSampleIO", lambda *a, **kw: io)
    monkeypatch.setattr(system_identification, "precise_sleep_until", lambda *a, **kw: None)
    buf = GrowableChannelBuffer(["inp", "out"])
    with pytest.raises(ValueError, match=error):
        obj._static_worker_nidaq(buf, threading.Event(), sweep)
    assert not buf.count and not sweep.points
    assert nidaq.written[-1] == 0


def test_cancelling_after_the_step_stops_before_prbs_generation(model, monkeypatch, nidaq):
    from unittest.mock import Mock

    obj = model("nidaq", save=False, automatic_prbs=True, ao_min=1.0, ao_max=4.0)
    obj.show_step_progress = True
    progress = obj.fig = Mock()

    def recorded_step(worker, args):
        obj.time_var = [0.0, 0.1, 0.2]
        obj.input_time = [0.0, 0.01, 0.11]
        obj.out_read = [0.0, 0.1, 0.4]
        obj.inp_read = [1.0, 1.0, 4.0]
        obj.ni_timing = system_identification.NITiming(obj.device, 0.1, obj.channels)
        obj._step_plateau = 0

    monkeypatch.setattr(obj, "_orchestrate_acquisition", recorded_step)
    progress.process_events.side_effect = lambda: setattr(obj, "plot_closed_by_user", True)
    with pytest.warns(UserWarning, match="design cancelled"):
        assert not obj._automatic_prbs_preflight(0.1, arduino=False)
    progress.setWindowTitle.assert_called_once_with("Automatic PRBS — Designing excitation")
    progress.close.assert_called_once()
    assert obj.prbs_design is None and not nidaq.written


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_offline_short_record_rejected_before_output(model, board, arduino, nidaq):
    obj = model(board, ts=0.01, session_duration=1.26, prbs_bits=6, var_tb=1, save=False)
    obj.offline_search = True
    obj.cycles = 127
    with pytest.raises(ValueError, match="at least 3"):
        obj._excitation(0.01, arduino=board == "arduino")


@pytest.mark.parametrize("failure", ["clock", "trigger", "communication"])
def test_fixed_ni_pair_restarts_only_before_output(model, nidaq, monkeypatch, failure):
    from nidaqmx.errors import DaqError

    def reject(*args, **kwargs):
        raise DaqError("Cannot arm", -89120 if failure == "trigger" else -88705)

    if failure == "clock":
        monkeypatch.setattr(system_identification, "configure_ai_continuous", lambda *a, **k: False)
    else:
        monkeypatch.setattr(fakes._FakeStartTrigger, "cfg_dig_edge_start_trig", reject)
    obj = model("nidaq", save=False)
    run(obj, "nidaq")
    if failure == "communication":
        assert obj.identification_error and all(np.all(np.asarray(v) == 0) for v in nidaq.written)
    else:
        assert obj.identification_error is None and obj.acquired_model is not None
        assert obj.ni_timing.rate_hz is None and obj.ni_timing.paired
        assert obj.ni_timing.fallback_reason and all(np.ndim(v) == 0 for v in nidaq.written)
    assert all(not task.started for task in nidaq.tasks)


def test_incomplete_excitation_export_is_not_published(model, monkeypatch, tmp_path):
    from pathlib import Path

    from pydaq.utils import base as base_mod

    original = base_mod.save_timing_json

    def fail_metadata(directory, payload, *, section=None):
        if section == "excitation":
            raise OSError("disk full")
        return original(directory, payload, section=section)

    obj = model("nidaq", ts=0.04, session_duration=8)
    obj.excitation_kind = "chirp"
    obj.excitation_parameters = dict(
        start=0.8, end=8, sweep="linear", duration=1.6, amplitude=2, bias=2.5
    )
    monkeypatch.setattr(base_mod, "save_timing_json", fail_metadata)
    with pytest.warns(UserWarning, match="disk full"), pytest.raises(OSError, match="disk full"):
        run(obj, "nidaq")
    assert not list(Path(obj.path).iterdir())


def test_requested_voltage_tracks_each_sample_even_when_pwm_does_not_change(model, tmp_path):
    from pathlib import Path

    obj = model("arduino", ts=0.04, session_duration=8)
    obj.excitation_kind = "multisine"
    obj.excitation_parameters = dict(
        period=2, frequencies=[0.5], amplitudes=[0.12], phases=[0], bias=2.5, seed=1
    )
    run(obj, "arduino")
    time, requested, applied, _ = np.loadtxt(Path(obj.path) / "excitation.dat").T
    np.testing.assert_allclose(requested, obj.excitation_waveform.values[: len(time)])
    np.testing.assert_allclose(applied, obj.excitation_waveform.applied[: len(time)])


def test_fixed_ni_excitation_uses_actual_clock_for_ddc_replay(model, monkeypatch, tmp_path):
    import json
    from pathlib import Path

    from pydaq.utils.excitation import recording_offset

    monkeypatch.setattr(fakes._FakeTiming, "samp_clk_rate", property(lambda _: 24.75))
    obj = model("nidaq", ts=0.04, session_duration=8)
    obj.excitation_kind = "multisine"
    obj.excitation_parameters = dict(
        period=2, frequencies=[0.5], amplitudes=[0.12], phases=[0], bias=2.5, seed=1
    )
    run(obj, "nidaq")
    folder = Path(obj.path)
    assert [f.name for f in folder.glob("*.json")] == ["timing.json"]
    info = json.loads((folder / "timing.json").read_text())["excitation"]
    time = np.loadtxt(folder / "excitation.dat")[:, 0]
    period = np.median(np.diff(time))
    assert info["sample_period_s"] == pytest.approx(period)
    assert info["requested_sample_period_s"] == 0.04
    assert info["effective_parameters"]["period"] == pytest.approx(50 * period)
    assert recording_offset(info, len(time), period) == 0


def test_arduino_rejects_multilevel_excitation_on_digital_only_pin(model):
    obj = model("arduino", ts=0.04, session_duration=8, ao_channels=["D2"])
    obj.excitation_kind = "chirp"
    obj.excitation_parameters = dict(
        start=0.8, end=8, sweep="linear", duration=1.6, amplitude=2, bias=2.5
    )
    with pytest.warns(UserWarning, match="D2.*PWM"):
        obj.system_identification_arduino()
    assert (
        obj.identification_error
        and "D2" in obj.identification_error
        and "PWM" in obj.identification_error
    )
    assert obj.acquired_model is None


@pytest.mark.parametrize("choice", ["suggested", "keep", "cancel"])
def test_automatic_prbs_preflight_offers_timing_suggestion_and_honors_choice(
    model, monkeypatch, choice
):
    from types import SimpleNamespace

    from pydaq.guis import prbs_designer

    obj = model("nidaq", ts=0.05, session_duration=3.0, save=False, automatic_prbs=True)
    obj.show_step_progress = True

    def fake_orchestrate(worker, args):
        obj.time_var = np.arange(200) * 0.05
        obj.inp_read = np.where(obj.time_var >= 0.5, 5.0, 0.0)
        obj.out_read = np.where(
            obj.time_var >= 0.5, 3.0 * (1 - np.exp(-(obj.time_var - 0.5) / 1.2)), 0.0
        )
        obj.input_time = obj.time_var - 0.001
        obj.ni_timing = SimpleNamespace(rate_hz=20.0, paired=True, analysis_issue=lambda *a: None)
        obj._step_plateau = 0
        obj._applied_step_time = 0.5

    monkeypatch.setattr(obj, "_orchestrate_acquisition", fake_orchestrate)
    asked = []
    monkeypatch.setattr(
        prbs_designer, "ask_prbs_timing_suggestion", lambda *a, **k: (asked.append(a), choice)[1]
    )
    progress_shown = []
    real_show = prbs_designer.AutoPRBSProgressDialog.show
    monkeypatch.setattr(
        prbs_designer.AutoPRBSProgressDialog,
        "show",
        lambda self: (progress_shown.append(self), real_show(self))[1],
    )

    if choice == "cancel":
        with pytest.warns(UserWarning, match="cancelled"):
            ok = obj._automatic_prbs_preflight(0.05, arduino=False)
        assert not ok
        assert len(progress_shown) == 1
        assert "cancelled" in obj.identification_error.lower()
    else:
        ok = obj._automatic_prbs_preflight(0.05, arduino=False)
        assert ok
        assert len(progress_shown) == 1
        assert len(asked) == 1
        assert obj.prbs_design is not None
        if choice == "suggested":
            assert obj.session_duration > 3.0
        else:
            assert obj.session_duration == pytest.approx(3.0)
            count = obj._prbs_sample_count(0.05, arduino=False)
            assert (count - 1) * 0.05 <= 3.0 + 1e-6


def test_automatic_prbs_preflight_probes_at_fast_ts_and_retries_faster_for_fast_plant(
    model, monkeypatch
):
    from types import SimpleNamespace

    from pydaq.guis import prbs_designer

    # User configured a very coarse Ts = 1.0 s for a fast plant (tau = 0.015 s).
    obj = model("nidaq", ts=1.0, session_duration=20.0, save=False, automatic_prbs=True)
    obj.show_step_progress = True
    probed_ts = []

    def fake_orchestrate(worker, args):
        ts = obj.ts
        probed_ts.append(ts)
        n = 120
        t = np.arange(n) * ts
        step_t = 30 * ts
        obj.time_var = t
        obj.inp_read = np.where(t >= step_t, 5.0, 0.0)
        obj.out_read = np.where(t >= step_t, 3.0 * (1 - np.exp(-(t - step_t) / 0.015)), 0.0)
        obj.input_time = t - min(0.0005, ts * 0.1)
        obj.ni_timing = SimpleNamespace(
            rate_hz=1.0 / ts, paired=True, analysis_issue=lambda *a: None
        )
        obj._step_plateau = 0
        obj._applied_step_time = step_t

    monkeypatch.setattr(obj, "_orchestrate_acquisition", fake_orchestrate)
    asked = []
    monkeypatch.setattr(
        prbs_designer,
        "ask_prbs_timing_suggestion",
        lambda *a, **k: (asked.append(a), "suggested")[1],
    )

    ok = obj._automatic_prbs_preflight(1.0, arduino=False)
    assert ok
    # Must have probed at fast 10 ms first (NOT 1.0 s!) and suggested a faster Ts than 1.0 s.
    assert probed_ts[0] == pytest.approx(0.01)
    assert len(asked) == 1
    assert obj.ts < 0.015 / 3 + 1e-6
    assert obj.prbs_design is not None


def test_automatic_prbs_keeps_step_probe_and_recording_in_same_subfolder_on_repeated_runs(
    model, nidaq, tmp_path
):
    # Pre-populate the target folder with a prior recording (like Desktop on a 2nd run).
    (tmp_path / "time.dat").write_text("0.0\n", encoding="utf-8")
    (tmp_path / "prbs_step.json").write_text('{"previous": true}\n', encoding="utf-8")

    obj = model(
        "nidaq",
        ao_min=1,
        ao_max=4,
        session_duration=12,
        out_lag=1,
        inp_lag=1,
        automatic_prbs=True,
        save=True,
    )
    obj.path = str(tmp_path)
    nidaq.plant = Plant(0.9, 0.08, inputs=(0,), x0=0.8)
    run(obj, "nidaq")
    assert obj.identification_error is None
    import json

    # Previous root files must NOT be overwritten.
    assert '"previous": true' in (tmp_path / "prbs_step.json").read_text(encoding="utf-8")
    # New prbs_step.* and time.dat/timing.json must live together in one system_identification_* subfolder.
    subfolders = [
        p for p in tmp_path.iterdir() if p.is_dir() and p.name.startswith("system_identification_")
    ]
    assert len(subfolders) == 1
    sub = subfolders[0]
    assert (sub / "time.dat").exists()
    assert [f.name for f in sub.glob("*.json")] == ["timing.json"]
    timing = json.loads((sub / "timing.json").read_text(encoding="utf-8"))
    assert "prbs_step" in timing and "prbs_design" in timing


def test_probe_step_settling_time_measures_plant_and_restores_state(model, monkeypatch):
    from types import SimpleNamespace

    obj = model("nidaq", ao_min=0, ao_max=5, session_duration=22, save=False)

    def fake_orchestrate(worker, args):
        ts = obj.ts
        t = np.arange(400) * ts
        step_t = 60 * ts
        obj.time_var = t
        obj.inp_read = np.where(t >= step_t, 4.0, 1.0)
        obj.out_read = np.where(t >= step_t, 1.0 + 3.0 * (1 - np.exp(-(t - step_t) / 0.05)), 1.0)
        obj.input_time = t - 0.0005
        obj.ni_timing = SimpleNamespace(
            rate_hz=1.0 / ts, paired=True, analysis_issue=lambda *a: None
        )
        obj._step_plateau = 0
        obj._applied_step_time = step_t

    monkeypatch.setattr(obj, "_orchestrate_acquisition", fake_orchestrate)

    def state():
        return (
            obj.ao_min,
            obj.ao_max,
            obj.excitation_kind,
            obj.save,
            obj.ts,
            getattr(obj, "prbs_selection", None),
            getattr(obj, "prbs_design", None),
        )

    before = state()
    settling = obj._probe_step_settling_time(0.1, arduino=False, low=1.0, high=4.0)
    assert settling == pytest.approx(0.05 * 3, rel=0.4)
    assert state() == before
