"""Data-driven control: table inputs, tabs and experiment dialogs, with the real pyncbt."""

import threading
from types import SimpleNamespace

import numpy as np
import pytest
import shiboken6
from fakes import Plant, constant
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QLabel
from scipy.signal import lfilter

from pydaq.guis import data_driven_control_arduino_widget as arduino_tab
from pydaq.guis import data_driven_control_nidaq_widget as nidaq_tab
from pydaq.guis.data_driven_control_nidaq_window_dialog import (
    Data_Driven_Control_NIDAQ_Window_Dialog as NidaqDialog,
)
from pydaq.guis.data_driven_control_nidaq_window_dialog import Worker
from pydaq.guis.data_driven_control_window_dialog import (
    Data_Driven_Control_Window_Dialog as ArduinoDialog,
)
from pydaq.guis.data_driven_control_window_dialog import ExperimentWorker
from pydaq.guis.ddc_matrix_inputs import BetaTableInput, VectorTableInput
from pydaq.utils.signals import Signal

NUM_M, DEN_M = [0, 0, 0, 0.2], [1, -1.2, 0.4]  # unit DC gain
BETA = [([0] * i + [1], [1, -1]) for i in range(6)]


# --- Table inputs ------------------------------------------------------------


def test_vector_table(qtbot):
    table = VectorTableInput()
    qtbot.addWidget(table)
    table.setText("[[0, 1.5], [2]]")
    assert table.values() == [0, 1.5, 2]
    table.size_spin.setValue(5)
    assert table.values(allow_empty=True) == [0, 1.5, 2, 0, 0]
    with pytest.raises(ValueError, match="Coefficient 3"):
        table.values()
    table.size_spin.setValue(2)
    assert table.text() == "[0, 1.5]"
    table.set_values(np.array([3.0]))
    assert table.text() == "[3]"
    table.set_values((4, 5))
    table.clear()
    assert table.values() == [0]


def test_beta_table(qtbot):
    table = BetaTableInput()
    qtbot.addWidget(table)
    assert table.beta() == [([1], [1, -1]), ([0, 1], [1, -1])]
    table.rows_spin.setValue(1)
    table.num_cols_spin.setValue(3)
    table.den_cols_spin.setValue(1)
    assert table.beta() == [([1], [1])]  # empty trailing cells are dropped
    table.setText(repr(BETA))
    assert table.beta() == BETA and table.text() == repr(BETA)
    table.num_table.clearContents()
    with pytest.raises(ValueError, match="beta row 1"):
        table.toPlainText()


# --- Arduino tab -------------------------------------------------------------


@pytest.fixture
def tab(qtbot, tmp_path):
    widget = arduino_tab.Data_Driven_Control_Arduino_Widget()
    qtbot.addWidget(widget)
    widget.lineEdit_num_M.setText(repr(NUM_M))
    widget.lineEdit_den_M.setText(repr(DEN_M))
    widget.lineEdit_numerator.setText("[0, 0.2]")
    widget.lineEdit_denominator.setText("[1, -0.8]")
    widget.path_line_edit.setText(str(tmp_path))
    return widget


@pytest.fixture
def experiment_data(tmp_path):
    u = np.array(Signal(6, 101).prbs_final(cycles=600, ao_max=4), float)
    y = lfilter([0, 0.2], [1, -0.8], u)
    # pyncbt models r - u, so the reference must differ from the input
    files = {"u": u, "y": y, "r": u + y, "t": np.arange(600) * 0.05}
    for name, values in files.items():
        np.savetxt(tmp_path / f"{name}.dat", values)
    np.savetxt(tmp_path / "short.dat", u[:10])
    return tmp_path


def fill_paths(widget, folder, **names):
    for signal, name in names.items():
        getattr(widget, f"lineEdit_{signal}_data_path").setText(str(folder / name))


def test_default_reference_model_has_unit_gain(qtbot):
    widget = arduino_tab.Data_Driven_Control_Arduino_Widget()
    qtbot.addWidget(widget)
    gain = sum(widget.read_num_M_from_ui()) / sum(widget.read_den_M_from_ui())
    assert gain == pytest.approx(1)


def test_default_reference_model_has_one_sample_delay(qtbot):
    from pydaq.data_driven_control import DataDrivenControl

    widget = arduino_tab.Data_Driven_Control_Arduino_Widget()
    qtbot.addWidget(widget)
    num_m = widget.read_num_M_from_ui()
    den_m = widget.read_den_M_from_ui()
    np.testing.assert_allclose(num_m, [0.0, 0.2, 0.0])
    np.testing.assert_allclose(den_m, [1.0, -1.2, 0.4])
    u = np.array(Signal(6, 101).prbs_final(cycles=120, ao_max=5), float)
    y = lfilter([0.0, 0.679], [1.0, -0.321], u)
    t = np.arange(len(u)) * 0.05
    ddc = DataDrivenControl(rho=None, beta=BETA, setpoint=2.5, period=0.05)
    rho = np.asarray(ddc.tune_ncbt_open_loop(u, y, num_m, den_m, 0.05, t, 20, BETA), float)
    assert np.all(np.isfinite(rho)) and abs(rho[0]) > 0.1


@pytest.mark.parametrize("dialog_cls", [ArduinoDialog, NidaqDialog])
def test_ddc_prbs_input_curve_uses_step_mode(qtbot, dialog_cls):
    dlg = dialog_cls()
    qtbot.addWidget(dlg)
    assert dlg.plot_prbs._curves["u"].opts.get("stepMode") == "right"


@pytest.mark.parametrize(
    "files", [dict(u="u.dat", y="y.dat"), dict(u="u.dat", y="y.dat", t="t.dat")]
)
def test_estimate_open_loop(tab, errors, experiment_data, files):
    fill_paths(tab, experiment_data, **files)
    tab.pushButton_confirm.released.emit()
    assert not errors and len(tab.rho) == 6 and np.all(np.isfinite(tab.rho))
    assert "Open-loop" in tab.plainTextEdit_rho.toPlainText()


def test_estimate_closed_loop(tab, errors, experiment_data):
    fill_paths(tab, experiment_data, u="u.dat", y="y.dat", r="r.dat")
    tab.pushButton_confirm.released.emit()
    assert not errors and "Closed-loop" in tab.plainTextEdit_rho.toPlainText()


def test_combined_excitation_checks_recorded_timing_before_ncbt(experiment_data):
    from pydaq.utils.excitation import EXCITATION_HEADER

    u, y, t = (np.loadtxt(experiment_data / f"{name}.dat") for name in ("u", "y", "t"))
    path = experiment_data / "excitation.dat"

    def estimate():
        np.savetxt(path, np.column_stack((t, u, u, y)), header=EXCITATION_HEADER)
        return arduino_tab.estimate_rho_from_files(
            str(path),
            "",
            "",
            "",
            beta=BETA,
            num_M=NUM_M,
            den_M=DEN_M,
            period=0.05,
            l=20,
            numerator=[0, 0.2],
            denominator=[1, -0.8],
            setpoint=2.5,
            unit="V",
        )

    import json

    _, reference, display = estimate()
    assert np.all(np.isfinite(reference))
    assert "completeness unverified" in display
    metadata = path.with_suffix(".json")
    settings = dict(
        schema="pydaq-excitation-v1",
        planned_samples=len(u) + 1,
        recorded_samples=len(u),
        sample_period_s=0.05,
    )
    metadata.write_text(json.dumps(settings))
    with pytest.raises(ValueError, match="complete"):
        estimate()
    settings.update(mode="live", sample_period_s=0.1)
    metadata.write_text(json.dumps(settings))
    with pytest.raises(ValueError, match="period"):
        estimate()
    settings.update(sample_period_s=0.05)
    metadata.write_text(json.dumps(settings))
    np.testing.assert_allclose(estimate()[1], reference)
    original = u, y, t
    u, y, t = np.r_[0, u], np.r_[y, y[-1]], np.r_[t, t[-1] + 0.05]
    settings.update(mode="fixed", recorded_samples=len(u), command_offset_samples=1)
    metadata.write_text(json.dumps(settings))
    np.testing.assert_allclose(estimate()[1], reference)
    u, y, t = original
    metadata.unlink()
    t[100:] += 0.05
    with pytest.raises(ValueError, match="irregular sample timing"):
        estimate()


@pytest.mark.parametrize("fixture", ["tab", "ni_tab"])
def test_estimate_controller_from_combined_ddc_recording(request, fixture, errors, experiment_data):
    widget = request.getfixturevalue(fixture)
    u, y, t = (np.loadtxt(experiment_data / f"{name}.dat") for name in ("u", "y", "t"))
    widget.doubleSpinBox_period.setValue(0.05)
    fill_paths(widget, experiment_data, u="u.dat", y="y.dat", t="t.dat")
    widget.pushButton_confirm.click()
    expected = widget.rho.copy()

    np.savetxt(
        experiment_data / "prbs.dat",
        np.column_stack((t, u, y)),
        header="time_s applied_voltage_v measurement_v",
    )
    widget.lineEdit_y_data_path.clear()
    widget.lineEdit_t_data_path.clear()
    fill_paths(widget, experiment_data, u="prbs.dat")
    widget.pushButton_confirm.click()
    assert not errors
    np.testing.assert_array_equal(widget.rho, expected)

    r = np.loadtxt(experiment_data / "r.dat")
    pwm = np.rint(255 * u / 5)
    np.savetxt(
        experiment_data / "measurement.dat",
        np.column_stack((t, r, y)),
        header="time_s setpoint_v measurement_v",
    )
    np.savetxt(
        experiment_data / "control_action.dat",
        np.column_stack((pwm * 5.0 / 255, u + 1)),
        header="applied_voltage_v before_limits_v",
    )
    fill_paths(
        widget,
        experiment_data,
        u="control_action.dat",
        y="measurement.dat",
        r="measurement.dat",
        t="measurement.dat",
    )
    widget.pushButton_confirm.click()
    assert not errors and "Closed-loop" in widget.plainTextEdit_rho.toPlainText()
    expected = widget.rho.copy()

    np.savetxt(
        experiment_data / "measurement.dat",
        np.column_stack((r, y)),
        header="setpoint_v measurement_v",
    )
    np.savetxt(
        experiment_data / "control_action.dat",
        np.column_stack((pwm, u + 1)),
        header="pwm_count before_limits_v",
    )
    np.savetxt(experiment_data / "time.dat", t)
    fill_paths(widget, experiment_data, t="time.dat")
    widget.pushButton_confirm.click()
    assert not errors and "Closed-loop" in widget.plainTextEdit_rho.toPlainText()
    np.testing.assert_array_equal(widget.rho, expected)


@pytest.mark.parametrize(
    "files, message",
    [
        (dict(u="u.dat"), "Missing u or y"),
        (dict(u="no.dat", y="y.dat"), "Failed to load u"),
        (dict(u="u.dat", y="y.txt"), "Failed to load y"),
        (dict(u="u.dat", y="y.dat", t="no.dat"), "Failed to load t"),
        (dict(u="u.dat", y="y.dat", r="no.dat"), "Failed to load r"),
        (dict(u="u.dat", y="y.dat", r="short.dat"), "same length"),
        (dict(u="u.dat", y="y.dat", t="short.dat"), "same length"),
    ],
)
def test_estimation_problems_are_reported(tab, errors, experiment_data, files, message):
    fill_paths(tab, experiment_data, **files)
    with pytest.warns(UserWarning):
        tab.pushButton_confirm.released.emit()
    assert message in errors[0] and tab.rho is None


@pytest.mark.parametrize("content, message", [("", "empty"), ("nan\n", "invalid values")])
def test_bad_data_file(tmp_path, content, message):
    (tmp_path / "v.dat").write_text(content)
    with pytest.raises(ValueError, match=message):
        arduino_tab.load_vector_file(str(tmp_path / "v.dat"), "u")


def test_comma_separated_data_file(tmp_path):
    (tmp_path / "v.dat").write_text("1,2,3\n")
    np.testing.assert_array_equal(
        arduino_tab.load_vector_file(str(tmp_path / "v.dat"), "u"), [1, 2, 3]
    )


@pytest.mark.parametrize("beta", [None, "x", [], [1], [([], [1])], [([1], [])], [([1], [0, 1])]])
def test_invalid_beta(tab, beta):
    with pytest.raises(ValueError, match="beta"):
        tab.validate_beta(beta)


@pytest.mark.parametrize(
    "field, text",
    [
        ("num_M", ""),
        ("den_M", ""),
        ("den_M", "[0, 1]"),
        ("num_M", "[1,"),
        ("den_M", "[x]"),
    ],
)
def test_invalid_reference_model(tab, monkeypatch, field, text):
    class Text:
        def text(self):
            return text

    monkeypatch.setattr(tab, f"lineEdit_{field}", Text())
    with pytest.raises(ValueError, match=field):
        getattr(tab, f"read_{field}_from_ui")()


def test_structure_and_file_buttons(tab, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("chosen.dat", ""))
    for signal in "uyrt":
        getattr(tab, f"locate_{signal}_file")()
        assert getattr(tab, f"lineEdit_{signal}_data_path").text() == "chosen.dat"
    tab.locate_path()
    tab.update_values("rho text", 3)
    assert tab.doubleSpinBox_setpoint.value() == 3


@pytest.mark.parametrize("simulate", [True, False])
def test_start_opens_the_dialog_with_the_form(tab, monkeypatch, simulate, qtbot):
    opened = []
    monkeypatch.setattr(ArduinoDialog, "exec", lambda self: opened.append(self))
    if simulate:
        tab.yes_simulate_radio.click()
    tab.ao_channel_combo.setCurrentText("D9")
    tab.pushButton_start.clicked.emit()
    dialog = opened[0]
    qtbot.addWidget(dialog)
    assert dialog._incoming["simulate"] is simulate
    assert dialog.spin_ts.value() == (0.01 if simulate else 0.05)
    assert tab.doubleSpinBox_setpoint.value() == dialog.spin_setpoint.value() == 2.5
    assert dialog.spin_vmax.value() == (4.0 if simulate else 5.0)
    assert dialog.spin_umax.value() == 5.0
    assert dialog.edit_beta.beta() == tab.beta
    assert dialog.combo_pwm.currentText() == ("D3" if simulate else "D9")


@pytest.mark.parametrize("fixture,dialog_type", [("tab", ArduinoDialog), ("ni_tab", NidaqDialog)])
def test_ddc_period_is_validated_before_opening_cycle(
    request, fixture, dialog_type, errors, monkeypatch, qtbot
):
    widget = request.getfixturevalue(fixture)
    opened = []

    # Invalid periods can leave a dialog that never reaches exec().
    def create_dialog(parent):
        dialog = dialog_type(parent)
        qtbot.addWidget(dialog)
        return dialog

    module = arduino_tab if dialog_type is ArduinoDialog else nidaq_tab
    monkeypatch.setattr(module, dialog_type.__name__, create_dialog)
    monkeypatch.setattr(dialog_type, "exec", lambda self: opened.append(self))
    widget.doubleSpinBox_period.setValue(0.0005)
    widget.pushButton_start.click()
    assert not opened and "at least 0.001 s" in errors[0]
    widget.doubleSpinBox_period.setValue(0.001)
    widget.pushButton_start.click()
    assert len(opened) == 1 and opened[0].spin_ts.value() == 0.001
    assert opened[0].spin_ts.isHidden()
    assert opened[0].cycle_period.text() == "Sample period · 1 ms (1000 Hz)"
    opened[0].close()


def test_start_without_port_shows_a_message(tab, qtbot, errors):
    tab.comboBox_arduino.clear()
    with qtbot.capture_exceptions() as raised:
        tab.pushButton_start.clicked.emit()
    assert not raised and errors


def test_every_offered_output_pin_is_usable(tab, qtbot):
    dialog = ArduinoDialog()
    qtbot.addWidget(dialog)
    offered = {tab.ao_channel_combo.itemText(i) for i in range(tab.ao_channel_combo.count())}
    assert offered <= {dialog.combo_pwm.itemText(i) for i in range(dialog.combo_pwm.count())}
    assert dialog.combo_pwm.currentText() == "D3"
    assert dialog.combo_ai.itemText(dialog.combo_ai.count() - 1) == "A15"


# --- Arduino experiment ------------------------------------------------------


# The tests below hold `keep = dialog.worker`: the dialog drops its last reference while the
# worker thread is still emitting, which crashes the interpreter (B33, no xfail can catch that).


def wait_thread(qtbot, thread):
    """Destroying a dialog while its thread still runs crashes Qt (see B32)."""
    qtbot.waitUntil(lambda: not shiboken6.isValid(thread) or thread.isFinished(), timeout=20000)


def track_cycle(qtbot, window):
    def stop_cycle(dialog):
        dialog.timer.stop()
        if dialog.thread is not None:
            if isinstance(dialog, ArduinoDialog):
                dialog.stop_cycle()
            else:
                dialog.stop()
            qtbot.waitUntil(lambda: dialog.thread is None, timeout=20000)

    qtbot.addWidget(window, before_close_func=stop_cycle)


@pytest.fixture
def dialog(qtbot, arduino, clock, tmp_path):
    arduino._stream_period_us = 10000
    arduino.plant = Plant(
        0.8, 0.2, inputs=(9,)
    )  # u(k), sent with scan k, drives y(k+1) as on a Mega
    window = ArduinoDialog()
    track_cycle(qtbot, window)
    window.set_parameters(
        None,
        BETA,
        "[0, 0.2]",
        "[1, -0.8]",
        2,
        "Voltage (V)",
        "",
        "",
        0.01,
        str(tmp_path),
        False,
        num_M=NUM_M,
        den_M=DEN_M,
    )
    window.spin_collection_time.setValue(6)
    window.spin_control_time.setValue(1)
    window.combo_pwm.setCurrentText("D9")
    assert window.auto_prbs.isChecked()
    window.auto_prbs.setChecked(False)
    return window


def finish(window, qtbot):
    """Wait for the Arduino DDC worker to finish before dispatching queued GUI updates."""
    finished = threading.Event()
    original_init = ExperimentWorker.__init__

    def init(worker, *args, **kwargs):
        original_init(worker, *args, **kwargs)
        worker.finished.connect(lambda _: finished.set(), Qt.DirectConnection)

    with qtbot.capture_exceptions():  # showing rho fails (B30), the cycle goes on
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(ExperimentWorker, "__init__", init)
            window.button_start.click()
        thread = window.thread
        _keep = window.worker
        if thread is not None:
            assert finished.wait(15), "Arduino DDC worker did not finish"
        # QThread.isFinished() can precede the GUI slot that restores the controls.
        qtbot.waitUntil(
            lambda: window.last_result is not None and window.thread is None, timeout=20000
        )
        if thread is not None:
            wait_thread(qtbot, thread)
    return window.last_result


def test_estimated_rho_is_shown(dialog, qtbot):
    dialog.check_board("arduino", "COM1", ["D9"], ["A0"], None, True)
    with qtbot.capture_exceptions() as raised:
        dialog.button_start.click()
        thread = dialog.thread
        _keep = dialog.worker
        qtbot.waitUntil(lambda: dialog.last_result is not None, timeout=20000)
        wait_thread(qtbot, thread)
    assert not raised and dialog.edit_rho.toPlainText()


def test_arduino_prbs_preview_shows_quantized_levels_after_control_limits(dialog):
    dialog.check_board("arduino", "COM1", ["D9"], ["A0"], None, False)
    axis = dialog.plot_prbs.panel("prbs").getAxis("right")
    assert axis.isVisible()
    dialog.spin_vmin.setValue(0)
    dialog.spin_vmax.setValue(2.5)
    assert dialog.label_prbs_pwm.text() == "PWM levels · 0/255 (0%) and 128/255 (50.2%)"
    dialog.spin_umax.setValue(4)
    dialog.spin_vmin.setValue(0.5)
    dialog.spin_vmax.setValue(4.5)
    assert dialog.label_prbs_pwm.text() == "PWM levels · 26/255 (10.2%) and 204/255 (80%)"
    dialog.spin_umax.setValue(5)
    assert dialog.label_prbs_pwm.text() == "PWM levels · 26/255 (10.2%) and 230/255 (90.2%)"
    dialog.check_board("arduino", None, [], [], None, True)
    assert dialog.label_prbs_pwm.isHidden()
    assert not axis.isVisible()


@pytest.mark.parametrize("simulate", [True, False], ids=["simulated", "hardware"])
def test_complete_cycle(dialog, qtbot, errors, arduino, tmp_path, simulate):
    arduino.jitter = {1: 8}
    dialog.check_board("arduino", "COM1", ["D9"], ["A0"], None, simulate)
    dialog.check_save.setChecked(True)
    result = finish(dialog, qtbot)
    assert not errors and result["ok"] and len(result["rho"]) == 6
    assert result["data"]["measurement"][-1] == pytest.approx(2, abs=0.1)
    assert_cycle_exports(tmp_path, result, dialog.edit_beta.toPlainText())
    folder = next(
        p for p in tmp_path.iterdir() if p.is_dir() and p.name.startswith("data_driven_control_")
    )
    assert len(np.loadtxt(folder / "time.dat")) == 101
    assert bool(arduino.sent) is not simulate
    if not simulate:
        assert np.loadtxt(folder / "prbs.dat")[1, 0] == 0.010008
        assert np.loadtxt(folder / "time.dat")[0] == 0
        assert arduino.sent[-1] == "9:0" and not arduino.is_open
        # S1 reports write events in the board clock and a copy in seconds.
        result["clocks"]["control"].events = [(1, 12345)]
        result["data"]["control_write_time"] = [0.012345]
        confirmed = tmp_path / "confirmed"
        dialog.save_data(confirmed)
        assert_cycle_exports(confirmed, result, dialog.edit_beta.toPlainText())
    dialog._draw()


def assert_cycle_exports(path, result, basis):
    import ast
    import json

    if not (path / "timing.json").is_file():
        folders = sorted(
            p for p in path.iterdir() if p.is_dir() and p.name.startswith("data_driven_control_")
        )
        assert folders, f"Expected a data_driven_control_* folder inside {path}"
        path = folders[-1]
    assert [f.name for f in path.glob("*.json")] == ["timing.json"]
    clocks = result.get("clocks", {})
    timing = json.loads((path / "timing.json").read_text())
    tables = {
        "prbs.dat": {
            "time_s": "collection_time",
            "applied_voltage_v": "collection_input",
            "measurement_v": "collection_output",
        },
        "measurement.dat": {"setpoint_v": "reference", "measurement_v": "measurement"},
        "control_action.dat": {
            **({"pwm_count": "pwm_level"} if clocks else {"applied_voltage_v": "control_action"}),
            "before_limits_v": "raw_control",
        },
    }
    data = result["data"]
    diagnostics = {
        key: data[key] for key in ("valid_frames", "invalid_frames", "timeouts") if key in data
    }
    for phase, summary in result.get("timing", {}).items():
        if summary["source"] != "simulation":
            key = f"{phase}_write_time"
            diagnostics[key] = data[key]
    for filename, fields in tables.items():
        with (path / filename).open() as stream:
            columns = stream.readline().removeprefix("# ").split()
        assert columns == [name for name, key in fields.items() if key in data]
        matrix = np.loadtxt(path / filename, ndmin=2)
        for column, name in enumerate(columns):
            key = fields[name]
            np.testing.assert_array_equal(matrix[:, column], data[key])
        if filename == "control_action.dat" and clocks:
            np.testing.assert_array_equal(matrix[:, 0] * 5.0 / 255, data["control_action"])
    np.testing.assert_array_equal(np.loadtxt(path / "time.dat"), data["control_time"])
    np.testing.assert_array_equal(timing["controller_coefficients"], result["rho"])
    assert timing["controller_basis"] == json.loads(json.dumps(ast.literal_eval(basis)))
    assert timing["diagnostics"] == diagnostics
    for phase, clock in clocks.items():
        assert timing[phase]["origin_us"] == clock.parser.origin
        assert timing[phase]["output_events_us"] == json.loads(json.dumps(clock.events))
    for phase, summary in result.get("timing", {}).items():
        assert timing[phase] == summary
    assert {file.name for file in path.iterdir()} <= {*tables, "time.dat", "timing.json", "Desktop"}


def config(window, simulate=False, **changes):
    window.check_board("arduino", "COM1", ["D9"], ["A0"], None, simulate)
    return {**window._cfg(), **changes}


def run_worker(cfg):
    worker, messages, results = ExperimentWorker(cfg), [], []
    worker.error.connect(messages.append)
    worker.finished.connect(results.append)
    worker.run()
    assert results[0]["ok"] is False
    return messages


@pytest.mark.parametrize(
    "frame, message",
    [(b"", "did not return"), (b"1,2\r\n", "Incomplete"), (b"a,1,1,1,1,1\r\n", "Invalid Arduino")],
)
def test_bad_frames_abort_the_experiment(dialog, arduino, monkeypatch, frame, message):
    cfg = config(dialog)
    monkeypatch.setattr(arduino, "_make_v2_frame", lambda mask: frame)
    assert message in run_worker(cfg)[0]
    assert not arduino.is_open


def test_experiment_needs_the_pydaq_firmware(dialog, arduino):
    arduino.legacy_firmware = True
    assert "Tools > Hardware Setup" in run_worker(config(dialog))[0]
    assert not arduino.is_open


def test_opening_the_board_does_not_wait_for_a_text_line(dialog, arduino, monkeypatch):
    """The firmware v2 is silent: any reading without an answer costs the whole timeout."""
    silent = []
    readline = arduino.readline

    def spy():
        line = readline()
        silent.append(line == b"")
        return line

    monkeypatch.setattr(arduino, "readline", spy)
    ExperimentWorker(config(dialog))._open()
    assert silent == [False]


def test_constant_output_is_not_identified(dialog, arduino):
    arduino.plant = constant(ch0=2.0)
    assert "constant or invalid" in run_worker(config(dialog))[0]


@pytest.mark.parametrize(
    "changes, message",
    [
        (dict(plant_den=np.array([1.0, -2.0])), "unstable"),
        (dict(plant_num=np.array([0.0])), "non-zero"),
        (dict(plant_num=np.array([np.nan])), "finite"),
        (dict(cycles=10), "Insufficient samples"),
    ],
)
def test_bad_experiment_settings(dialog, changes, message):
    assert message in run_worker(config(dialog, simulate=True, **changes))[0]


def test_stopped_before_starting(dialog):
    worker = ExperimentWorker(config(dialog, simulate=True))
    states, errors_seen = [], []
    worker.state.connect(states.append)
    worker.error.connect(errors_seen.append)
    worker.request_stop()
    worker.run()
    assert states[-1] == "STOPPED" and not errors_seen


def test_arduino_simulator_keeps_the_delay(dialog):
    worker = ExperimentWorker(config(dialog, simulate=True, plant_num=np.array([0, 0, 0.2])))
    state = worker._make_simulator()
    assert [worker._sim_step(1, state) for _ in range(3)] == pytest.approx([0, 0, 0.2])


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda d: d.spin_vmin.setValue(4), "PRBS voltage"),
        (lambda d: d.spin_umin.setValue(5), "control output"),
        (lambda d: d.spin_umin.setValue(1), "safe output"),
        (lambda d: d.combo_serial.clear(), "serial port"),
    ],
)
def test_invalid_dialog_settings(dialog, errors, change, message):
    change(dialog)
    dialog.button_start.click()
    assert message in errors[0] and dialog.worker is None


@pytest.fixture
def active_dialog(dialog, monkeypatch):
    """Pause after the first control sample so the GUI can request a stop."""
    wait = ExperimentWorker._wait

    def wait_for_stop(worker, target):
        if worker.control_buffer.count == 1:
            worker.stop_event.wait(timeout=5)
        else:
            wait(worker, target)

    monkeypatch.setattr(ExperimentWorker, "_wait", wait_for_stop)
    dialog.check_board("arduino", "COM1", ["D9"], ["A0"], None, True)
    return dialog


def test_dialog_buttons(active_dialog, qtbot, errors):
    dialog = active_dialog
    dialog.apply_setpoint()
    assert "next run" in dialog.label_status.text()
    with qtbot.capture_exceptions():  # B30
        dialog.button_start.click()
        thread = dialog.thread
        keep = dialog.worker
        dialog.start_complete_cycle()  # ignored while running
        dialog.spin_setpoint.setValue(3)
        dialog.apply_setpoint()
        assert "updated to 3" in dialog.label_status.text()
        qtbot.waitUntil(lambda: dialog.control_buffer.count > 0, timeout=20000)
    dialog.refresh_ports()
    dialog.browse()
    dialog.stop_cycle()
    assert keep.stop_event.is_set()
    qtbot.waitUntil(lambda: dialog.last_result is not None)
    wait_thread(qtbot, thread)


def test_closing_the_dialog_stops_the_experiment(active_dialog, qtbot):
    dialog = active_dialog
    with qtbot.capture_exceptions():  # B30
        dialog.button_start.click()
        qtbot.waitUntil(lambda: dialog.control_buffer.count > 0, timeout=20000)
    thread, _keep = dialog.thread, dialog.worker
    dialog.show()
    try:
        dialog.close()  # the question is answered with Yes
        # It may wait for the thread before closing, but must not close and leave it running.
        assert dialog.isVisible() or not thread.isRunning()
        qtbot.waitUntil(lambda: not dialog.isVisible(), timeout=10000)
    finally:
        qtbot.waitUntil(lambda: dialog.last_result is not None)
        wait_thread(qtbot, thread)


def test_failed_cycle_shows_the_error(dialog, qtbot, errors, arduino, monkeypatch):
    monkeypatch.setattr(arduino, "_make_v2_frame", lambda mask: b"")
    dialog.check_board("arduino", "COM1", ["D9"], ["A0"], None, False)
    assert finish(dialog, qtbot)["ok"] is False
    assert "did not return" in errors[0] and dialog.button_start.isEnabled()
    assert "did not return" in dialog.label_status.text()
    assert dialog.tabs.currentWidget() is dialog.tab_prbs


def test_worker_and_thread_cleared_only_after_thread_finished(dialog, qtbot):
    """Worker and thread references must stay alive until QThread.finished (B33)."""
    dialog.check_board("arduino", "COM1", ["D9"], ["A0"], None, True)
    seen_in_finished = {}
    orig_finished = dialog._finished

    def spy_finished(result):
        orig_finished(result)
        seen_in_finished["worker"] = dialog.worker
        seen_in_finished["thread"] = dialog.thread

    dialog._finished = spy_finished
    dialog.button_start.click()
    thread = dialog.thread
    qtbot.waitUntil(lambda: dialog.last_result is not None and dialog.thread is None, timeout=20000)
    if thread is not None:
        wait_thread(qtbot, thread)
    assert seen_in_finished["worker"] is not None
    assert seen_in_finished["thread"] is not None
    assert dialog.worker is None and dialog.thread is None


# --- NI-DAQ tab and experiment -----------------------------------------------


@pytest.fixture
def ni_tab(qtbot, nidaq, tmp_path):
    widget = nidaq_tab.Data_Driven_Control_NIDAQ_Widget()
    qtbot.addWidget(widget)
    widget.lineEdit_num_M.setText(repr(NUM_M))
    widget.lineEdit_den_M.setText(repr(DEN_M))
    widget.plainTextEdit_beta.setPlainText(repr(BETA))
    widget.lineEdit_numerator.setText("[0, 0.2]")
    widget.lineEdit_denominator.setText("[1, -0.8]")
    widget.doubleSpinBox_period.setValue(0.001)
    widget.path_line_edit.setText(str(tmp_path))
    return widget


def test_nidaq_confirm_shows_the_structure(ni_tab, errors):
    ni_tab.pushButton_confirm.click()
    assert not errors and "beta entries: 6" in ni_tab.plainTextEdit_rho.toPlainText()


@pytest.mark.parametrize("name, message", [("u.txt", "Only PyDAQ"), ("no.dat", "File not found")])
def test_nidaq_confirm_checks_the_files(ni_tab, errors, tmp_path, name, message):
    ni_tab.lineEdit_u_data_path.setText(str(tmp_path / name))
    ni_tab.pushButton_confirm.click()
    assert message in errors[0]


def test_nidaq_tab_buttons(ni_tab, monkeypatch, errors):
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("chosen.dat", ""))
    for signal in "uyrt":
        getattr(ni_tab, f"pushButton_load_{signal}").click()
        assert getattr(ni_tab, f"lineEdit_{signal}_data_path").text() == "chosen.dat"
    ni_tab.path_folder_browse.click()
    ni_tab.reload_devices.click()
    assert ni_tab.ai_channel_combo.currentText() == "Dev1/ai0"
    ni_tab.lineEdit_num_M.size_spin.setValue(8)
    ni_tab.pushButton_confirm.click()
    ni_tab.pushButton_start.click()
    assert "Invalid num_M" in errors[-1]


@pytest.mark.parametrize(
    "driver, message", [("nidaq", "No NI-DAQ device"), ("no_driver", "NI-DAQmx drivers not found")]
)
def test_nidaq_start_without_device(ni_tab, errors, request, driver, message):
    request.getfixturevalue(driver)
    ni_tab.device_combo.clear()
    ni_tab.pushButton_start.click()
    assert message in errors[0]


@pytest.fixture
def ni_dialog(ni_tab, monkeypatch, nidaq, qtbot):
    """Open the dialog from the tab, then configure a short real-time experiment."""

    def make(simulate):
        nidaq.plant = Plant(0.8, 0.2, inputs=(0,), delay=2)
        opened = []
        monkeypatch.setattr(NidaqDialog, "exec", lambda self: opened.append(self))
        if simulate:
            ni_tab.yes_simulate_radio.click()
        ni_tab.pushButton_start.click()
        window = opened[0]
        track_cycle(qtbot, window)
        assert window.auto_prbs.isChecked()
        window.auto_prbs.setChecked(False)
        window.spin_collection_time.setValue(0.6)
        window.spin_control_time.setValue(0.1)
        return window

    return make


def wait_nidaq(window, qtbot):
    qtbot.waitUntil(lambda: window.result is not None and window.thread is None, timeout=20000)


def finish_nidaq(window, qtbot):
    """Wait for a complete cycle before dispatching queued GUI updates."""
    finished = threading.Event()
    original_init = Worker.__init__

    def init(worker, config):
        original_init(worker, config)
        worker.finished.connect(lambda _: finished.set(), Qt.DirectConnection)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Worker, "__init__", init)
        window.button_start.click()
    thread = window.thread
    assert finished.wait(10), "NI-DAQ worker did not finish"
    wait_nidaq(window, qtbot)
    if thread is not None:
        wait_thread(qtbot, thread)
    window.draw()
    return window.result


def assert_nidaq_estimation(window, result):
    assert window.label_design_status.text() == "Valid"
    assert int(window.label_samples_used.text()) == len(result["data"]["collection_time"])
    elapsed_text = window.label_estimation_time.text()
    assert (
        elapsed_text.endswith(" s")
        and len(elapsed_text[:-2].split(".")[-1]) == 5
        and float(elapsed_text[:-2]) >= 0
    )
    displayed_rho = np.fromstring(window.edit_rho.toPlainText().strip("[]"), sep=" ")
    np.testing.assert_allclose(displayed_rho, result["rho"], atol=1e-8)


def test_nidaq_simulated_cycle(ni_dialog, qtbot, errors, nidaq):
    window = ni_dialog(True)
    result = finish_nidaq(window, qtbot)
    assert not errors and len(result["rho"]) == 6 and len(result["data"]["measurement"]) == 101
    assert_nidaq_estimation(window, result)
    assert "Simulation" in window.label_status.text() and "Finished" in window.label_status.text()
    assert not nidaq.tasks


def test_nidaq_hardware_cycle(ni_dialog, qtbot, errors, nidaq, clock):
    window = ni_dialog(False)
    result = finish_nidaq(window, qtbot)
    assert not errors and result["rho"] is not None and nidaq.written[-1] == 0
    assert_nidaq_estimation(window, result)


def test_nidaq_live_readouts(ni_dialog, qtbot, errors):
    window = ni_dialog(True)
    threads = []
    show_rho = window.edit_rho.setPlainText
    window.edit_rho.setPlainText = lambda text: (
        threads.append(threading.current_thread()),
        show_rho(text),
    )
    with qtbot.capture_exceptions() as raised:
        window.button_start.click()
        thread = window.thread
        qtbot.waitUntil(lambda: window.result is not None and window.thread is None, timeout=20000)
        if thread is not None:
            wait_thread(qtbot, thread)
    assert not raised and window.label_current_y.text().endswith(" V")
    assert threads == [threading.main_thread()] and window.edit_rho.toPlainText()  # B77

    window.spin_collection_time.setValue(3600)
    window.button_start.click()
    thread = window.thread
    assert window.result is None and not window.edit_rho.toPlainText()
    assert window.label_samples_used.text() == "0"
    assert window.label_design_status.text() == "Not estimated"
    qtbot.waitUntil(lambda: window.prbs_buffer.count > 0)
    window.button_stop.click()  # a requested stop is not an error (B77)
    wait_nidaq(window, qtbot)
    if thread is not None:
        wait_thread(qtbot, thread)
    assert not errors and window.label_state.text() == "STOPPED"
    assert "Stopped" in window.label_status.text()
    assert window.result["rho"] is None and window.result["state"] == "STOPPED"


@pytest.mark.parametrize(
    "error", ["Could not estimate this controller", "NCbT returned non-finite coefficients"]
)
def test_ni_estimation_failure_is_reported(ni_dialog, qtbot, errors, monkeypatch, error):
    from pydaq.data_driven_control import DataDrivenControl

    def invalid_estimate(controller, *args):
        if error.startswith("NCbT"):
            return np.full(len(controller.beta), np.nan)
        raise ValueError(error)

    monkeypatch.setattr(DataDrivenControl, "tune_ncbt_open_loop", invalid_estimate)
    window = ni_dialog(True)
    result = finish_nidaq(window, qtbot)
    assert result["rho"] is None and not result["data"]["control_time"]
    assert any(error in message for message in errors)
    assert window.label_state.text() == "FAILED"
    assert result["state"] == "FAILED" and error in result["error"]
    assert error in window.label_status.text()
    assert window.label_design_status.text() == "Failed"
    assert window.tabs.currentWidget() is window.tab_prbs


def nidaq_config(window, **changes):
    return {**window.cfg(), **changes}


@pytest.mark.parametrize(
    "changes, message",
    [
        (dict(pd=np.array([1.0, -2.0])), "unstable"),
        (dict(pn=np.array([0.0])), "non-zero"),
        (dict(pn=np.array([np.inf])), "finite"),
        (dict(vmin=0.0, vmax=0.0), "constant"),
    ],
)
def test_nidaq_bad_settings(ni_dialog, changes, message):
    worker, messages = Worker(nidaq_config(ni_dialog(True), **changes)), []
    worker.error.connect(messages.append)
    worker.run()
    assert message in messages[0]


def test_nidaq_simulator_keeps_the_delay(ni_dialog):
    worker = Worker(nidaq_config(ni_dialog(True), pn=np.array([0, 0, 0.2])))
    state = worker.sim()
    assert [worker.simstep(1, state) for _ in range(3)] == pytest.approx([0, 0, 0.2])


def test_simulators_normalize_b_by_original_a0(dialog, ni_dialog):
    """Simulated plant must divide b by original a[0], not 1.0 after normalizing a (B74)."""
    ard_worker = ExperimentWorker(
        config(
            dialog, simulate=True, plant_num=np.array([0.0, 0.4]), plant_den=np.array([2.0, -1.6])
        )
    )
    b_ard, a_ard, _ = ard_worker._make_simulator()
    np.testing.assert_allclose(b_ard, [0.0, 0.2])
    np.testing.assert_allclose(a_ard, [1.0, -0.8])

    ni_worker = Worker(
        nidaq_config(ni_dialog(True), pn=np.array([0.0, 0.4]), pd=np.array([2.0, -1.6]))
    )
    b_ni, a_ni, _ = ni_worker.sim()
    np.testing.assert_allclose(b_ni, [0.0, 0.2])
    np.testing.assert_allclose(a_ni, [1.0, -0.8])


def test_nidaq_invalid_form(ni_dialog, errors):
    window = ni_dialog(True)
    window.edit_num_M.size_spin.setValue(9)
    window.button_start.click()
    assert errors and window.worker is None


def test_nidaq_dialog_rechecks_selected_input(ni_dialog, nidaq, errors):
    from nidaqmx.constants import TerminalConfiguration as Terminal

    nidaq.ai_term_cfgs["Dev1/ai1"] = [Terminal.RSE]
    window = ni_dialog(False)
    assert window.combo_ai.findText("Dev1/ai1") == -1
    window.combo_terminal.setCurrentText("RSE")
    window.combo_ai.setCurrentText("Dev1/ai1")
    window.combo_terminal.setCurrentText("Diff")
    assert not window.combo_ai.currentText()
    window.button_start.click()
    assert not nidaq.tasks and window.worker is None
    assert any("Dev1/ai1" in error and "Diff" in error for error in errors)


@pytest.mark.parametrize("action", ["accept", "reject"])
def test_nidaq_dialog_keeps_result_on_exit(ni_dialog, qtbot, action):
    window = ni_dialog(True)
    result = finish_nidaq(window, qtbot)
    window.show()
    getattr(window, action)()
    assert not window.isVisible()
    assert window.result is result


@pytest.mark.parametrize("escape", [False, True])
def test_nidaq_close_stops_the_experiment_first(ni_dialog, qtbot, escape):
    window = ni_dialog(True)
    window.spin_control_time.setValue(3600)
    window.show()
    with qtbot.capture_exceptions():  # B31: queued samples keep failing until the thread ends
        window.button_start.click()
        window.button_start.click()
        window.spin_setpoint.setValue(3)
        qtbot.waitUntil(lambda: window.control_buffer.count > 0, timeout=20000)
        if escape:
            qtbot.keyClick(window, Qt.Key_Escape)
        else:
            window.close()
        assert window.isVisible() and "Stopping" in window.label_status.text()
        window.close()
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=10000)
        assert window.thread is None
    assert window.label_state.text() == "STOPPED"
    assert window.result["rho"] is not None and window.result["state"] == "STOPPED"
    assert window.label_design_status.text() == "Valid"
    window.browse()


def test_nidaq_dialog_applies_config_saves_clears_and_closes_tasks(
    ni_dialog, qtbot, nidaq, monkeypatch, tmp_path
):
    """NI-DAQ DDC dialog must apply l/ai/ao, clear plots on rerun, save files, and close tasks on write error (B77)."""
    import fakes

    window = ni_dialog(True)
    window.set_parameters(
        "Dev1",
        "Dev1/ai1",
        "Dev1/ao1",
        "Diff",
        0.001,
        2.0,
        BETA,
        NUM_M,
        DEN_M,
        12,
        True,
        "[0, 0.2]",
        "[1, -0.8]",
        str(tmp_path),
        True,
    )
    assert window.spin_l.value() == 12
    assert window.combo_ai.currentText() == "Dev1/ai1"
    assert window.combo_ao.currentText() == "Dev1/ao1"

    window.prbs_buffer.append_sample(999.0, {"u": 0.0, "y": 0.0})
    result = finish_nidaq(window, qtbot)
    assert window.prbs_buffer.snapshot()[0][0] != 999.0
    assert_cycle_exports(tmp_path, result, window.edit_beta.toPlainText())

    # Worker finally must close both ao and ai even if ao.write(SAFE) raises
    real_write = fakes.FakeTask.write

    def flaky_write(task, val, **kwargs):
        if val == 0.0:
            raise OSError("unplugged")
        return real_write(task, val, **kwargs)

    monkeypatch.setattr(fakes.FakeTask, "write", flaky_write)
    before_tasks = len(nidaq.tasks)
    worker = Worker(nidaq_config(window, simulate=False))
    worker.run()
    assert len(nidaq.tasks) > before_tasks and nidaq.closed == len(nidaq.tasks)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_worker_is_released_only_after_its_thread_ends(request, board):
    """finished is emitted before the thread deletes the worker: releasing it earlier corrupts memory."""
    window = (
        request.getfixturevalue("dialog")
        if board == "arduino"
        else request.getfixturevalue("ni_dialog")(True)
    )
    worker, held = object(), []
    window.worker = worker
    window.thread = SimpleNamespace(wait=lambda: held.append(window.worker))
    window._thread_finished()
    assert held == [worker] and window.worker is None and window.thread is None


def test_arduino_plots_the_samples_that_are_saved(dialog, qtbot):
    """There is a single copy of the samples: the buffer the worker fills is the one the dialog draws."""
    dialog.check_board("arduino", "COM1", ["D9"], ["A0"], None, True)
    with qtbot.capture_exceptions():
        dialog.button_start.click()
        thread = dialog.thread
        assert dialog.prbs_buffer is dialog.worker.prbs_buffer
        assert dialog.control_buffer is dialog.worker.control_buffer
        qtbot.waitUntil(
            lambda: dialog.last_result is not None and dialog.thread is None, timeout=20000
        )
        if thread is not None:
            wait_thread(qtbot, thread)
    data, (t, control) = dialog.last_result["data"], dialog.control_buffer.snapshot()
    assert (
        len(t) > 5
        and data["control_time"] == t.tolist()
        and data["pwm_level"] == control["pwm"].tolist()
    )


def test_nidaq_plots_the_samples_that_are_saved(ni_dialog, qtbot):
    window = ni_dialog(True)
    data = finish_nidaq(window, qtbot)["data"]
    t, control = window.control_buffer.snapshot()
    assert (
        len(t) == 101
        and data["control_time"] == t.tolist()
        and data["control_action"] == control["u"].tolist()
    )


def test_negotiation_is_outside_collection_schedule(dialog, arduino, clock, monkeypatch):
    worker = ExperimentWorker(config(dialog))
    worker._open()
    write = arduino.write
    read_adc = arduino._current_counts
    starts, held_duties = [], []

    def slow_capability_check(message):
        if message.startswith(b"T:"):
            clock.now += 0.3
        elif message.startswith(b"P:"):
            starts.append(clock.now)
        write(message)

    def capture_held_duty():
        held_duties.append(arduino.duty.get(9, 0))
        return read_adc()

    monkeypatch.setattr(arduino, "write", slow_capability_check)
    monkeypatch.setattr(arduino, "_current_counts", capture_held_duty)
    monkeypatch.setattr(
        worker, "_wait", lambda target: setattr(clock, "now", max(clock.now, target))
    )
    worker._collect()
    assert starts[1] - starts[0] == pytest.approx(worker.cfg["Ts"])
    t, data = worker.prbs_buffer.snapshot()
    pwm = np.rint(data["u"] * 255 / 5).astype(int)
    np.testing.assert_array_equal(held_duties[: len(t)], np.r_[0, pwm[:-1]])
    indices, written_us = np.asarray(worker.clocks["collection"].events).T
    np.testing.assert_array_equal(indices, np.arange(len(t)))
    assert np.all(written_us > t * 1e6)


@pytest.mark.parametrize("periodic_input", [False, True], ids=["host-paced", "clocked-input"])
def test_ni_control_saves_applied_action_and_phase_clocks(
    ni_dialog, qtbot, tmp_path, clock, monkeypatch, nidaq, periodic_input
):
    import json

    from fakes import FakeDevice, FakeTask
    from nidaqmx.constants import AcquisitionType

    window = ni_dialog(False)

    # Advance a first-order plant between readings, using the voltage already held at the input.
    def read(task):
        task._read_pos += 1
        clock.now += 0.0001
        plant = nidaq.plant
        return float(plant.read()[0])

    def start(task):
        task._read_pos = 0
        task.started = True

    def write(task, value, **kwargs):
        clock.now += 0.0001
        nidaq.written.append(value)
        nidaq.plant.held[:] = value
        nidaq.plant.x = 0.8 * nidaq.plant.x + 0.2 * nidaq.plant.held

    monkeypatch.setattr(FakeTask, "read", read)
    monkeypatch.setattr(FakeTask, "write", write)
    if periodic_input:
        monkeypatch.setattr(
            FakeDevice, "ai_samp_modes", [AcquisitionType.CONTINUOUS], raising=False
        )
        monkeypatch.setattr(FakeTask, "avail_samp_per_chan", 0, raising=False)
        monkeypatch.setattr(FakeTask, "start", start)
    window.spin_vmin.setValue(0.5)
    result = finish_nidaq(window, qtbot)
    assert result["state"] == "FINISHED", result["error"]
    repeated = window.save_data(tmp_path)
    assert repeated.parent == tmp_path and repeated.name.startswith("data_driven_control_")
    data = result["data"]
    assert_cycle_exports(repeated, result, window.edit_beta.toPlainText())
    np.testing.assert_array_equal(
        np.loadtxt(repeated / "prbs.dat", usecols=1), data["collection_input"]
    )
    # u(k) is written right after the reading y(k) it was computed from
    np.testing.assert_allclose(data["control_action"], data["requested_control"])
    np.testing.assert_allclose(
        data["collection_output"], lfilter([0, 0.2], [1, -0.8], data["collection_input"])
    )
    for phase in ("collection", "control"):
        assert np.all(np.array(data[phase + "_write_time"]) > data[phase + "_time"])
        timing = result["timing"][phase]
        assert timing["strategy"] == ("B" if periodic_input else "C")
        assert len(timing["host_events"]) == len(data[phase + "_time"])
        assert all(len(event) == 5 and event[1] < event[4] for event in timing["host_events"])
    meta = json.loads((repeated / "timing.json").read_text())
    assert meta["control"]["samples"] == len(data["control_time"])


def test_ni_irregular_prbs_stops_before_design(ni_dialog, clock, monkeypatch):
    worker = Worker(nidaq_config(ni_dialog(False), cycles=100, Ts=0.01))
    messages, results = [], []
    worker.error.connect(messages.append)
    worker.finished.connect(results.append)

    def wait(target):
        clock.now = target + (0.004 if worker.prbs_buffer.count == 7 else 0.0)

    monkeypatch.setattr(worker, "wait", wait)
    worker.run()
    assert messages and "Irregular" in messages[0]
    assert results[0]["rho"] is None
    assert not results[0]["timing"]["collection"]["regular"]
    assert len(results[0]["data"]["collection_time"]) == 100


def test_output_pin_the_board_lacks_stops_before_driving_it(dialog, arduino):
    cfg = config(dialog, pwm_pin=44)
    assert "UNO has D2 to D19" in run_worker(cfg)[0]
    assert not any(c.startswith("P:") and "44:" in c for c in arduino.sent)


@pytest.mark.parametrize("finished", [True, False])
def test_arduino_tab_returns_the_result_of_the_session(tab, monkeypatch, finished, qtbot):
    result = {"ok": True, "rho": [0.5, 0.1], "data": {"reference": [1.0]}}

    def return_result(dialog):
        qtbot.addWidget(dialog)
        dialog.last_result = result if finished else None

    monkeypatch.setattr(ArduinoDialog, "exec", return_result)
    received = []
    tab.signals.returned.connect(received.append)
    tab.yes_simulate_radio.click()
    tab.pushButton_start.clicked.emit()
    assert received == ([{"rho": [0.5, 0.1], "data": {"reference": [1.0]}}] if finished else [])


@pytest.mark.parametrize("finished", [True, False])
def test_nidaq_tab_returns_the_result_of_the_session(ni_tab, monkeypatch, finished, qtbot):
    result = {"rho": [0.5], "data": {"reference": [1.0]}}

    def return_result(dialog):
        qtbot.addWidget(dialog)
        dialog.result = result if finished else None

    monkeypatch.setattr(NidaqDialog, "exec", return_result)
    received = []
    ni_tab.signals.returned.connect(received.append)
    ni_tab.yes_simulate_radio.click()
    ni_tab.pushButton_start.click()
    assert received == ([result] if finished else [])


@pytest.mark.parametrize(
    "files, mode",
    [
        (dict(u="u.dat", y="y.dat"), "Open-loop"),
        (dict(u="u.dat", y="y.dat", t="t.dat"), "Open-loop"),
        (dict(u="u.dat", y="y.dat", r="r.dat"), "Closed-loop"),
    ],
)
def test_nidaq_estimates_rho_from_files(ni_tab, errors, experiment_data, files, mode):
    fill_paths(ni_tab, experiment_data, **files)
    ni_tab.pushButton_confirm.click()
    assert not errors and len(ni_tab.rho) == 6 and np.all(np.isfinite(ni_tab.rho))
    assert mode in ni_tab.plainTextEdit_rho.toPlainText()


def test_nidaq_estimation_problems_are_reported(ni_tab, errors, experiment_data):
    fill_paths(ni_tab, experiment_data, u="u.dat", y="y.dat", r="short.dat")
    with pytest.warns(UserWarning):
        ni_tab.pushButton_confirm.click()
    assert "same length" in errors[0] and ni_tab.rho is None


# --- Loop timing: what NCbT designs is what runs ------------------------------

A_RC, B_RC, P_M = 0.8, 0.2, 0.7
IDEAL_RHO = [(1 - P_M) / B_RC, -A_RC * (1 - P_M) / B_RC, 0, 0, 0, 0]


@pytest.mark.parametrize(
    "form_type,dialog_type",
    [
        (arduino_tab.Data_Driven_Control_Arduino_Widget, ArduinoDialog),
        (nidaq_tab.Data_Driven_Control_NIDAQ_Widget, NidaqDialog),
    ],
)
def test_ddc_simulation_defaults_track_the_reference(
    form_type, dialog_type, qtbot, errors, monkeypatch, clock
):
    form = form_type()
    qtbot.addWidget(form)
    hardware = (
        form.doubleSpinBox_period.value(),
        form.doubleSpinBox_setpoint.value(),
        form.lineEdit_num_M.text(),
        form.lineEdit_den_M.text(),
    )
    opened = []
    monkeypatch.setattr(dialog_type, "exec", lambda self: opened.append(self))
    form.yes_simulate_radio.click()
    form.pushButton_start.click()
    (dialog,) = opened
    track_cycle(qtbot, dialog)
    dialog.auto_prbs.setChecked(False)
    assert dialog.spin_ts.value() == 0.01
    assert dialog.spin_setpoint.value() == 2.5
    result = finish(dialog, qtbot) if dialog_type is ArduinoDialog else finish_nidaq(dialog, qtbot)
    assert not errors
    np.testing.assert_allclose(result["rho"], [1.25, -1.0], atol=1e-6)
    data = result["data"]
    y, reference, u = (
        np.asarray(data[key]) for key in ("measurement", "reference", "control_action")
    )
    np.testing.assert_allclose(y[1:], 0.75 * y[:-1] + 0.25 * reference[:-1], atol=1e-6)
    np.testing.assert_allclose(y[14:], 2.5, atol=0.05)
    assert np.all((0 < u) & (u < 4))
    dialog.close()

    form.doubleSpinBox_setpoint.setValue(3)
    form.no_simulate_radio.click()
    assert hardware == (
        form.doubleSpinBox_period.value(),
        form.doubleSpinBox_setpoint.value(),
        form.lineEdit_num_M.text(),
        form.lineEdit_den_M.text(),
    )
    form.yes_simulate_radio.click()
    assert form.doubleSpinBox_setpoint.value() == 3


def test_simulated_cycle_follows_the_reference_model(dialog):
    worker = ExperimentWorker(
        config(
            dialog,
            simulate=True,
            plant_num=np.array([0, B_RC]),
            plant_den=np.array([1, -A_RC]),
            num_M=np.array([0, 1 - P_M]),
            den_M=np.array([1, -P_M]),
        )
    )
    results = []
    worker.finished.connect(results.append)
    worker.run()
    result = results[0]
    assert result["ok"]
    np.testing.assert_allclose(result["rho"], IDEAL_RHO, atol=1e-6)
    data = result["data"]
    expected = lfilter([0, 1 - P_M], [1, -P_M], data["reference"])
    np.testing.assert_allclose(data["measurement"], expected, atol=1e-6)


def test_design_uses_the_collection_as_recorded(dialog):
    """On the board, y(k) is read before u(k) is applied, the usual convention: no shift before NCbT."""
    worker = ExperimentWorker(
        config(dialog, num_M=np.array([0, 1 - P_M]), den_M=np.array([1, -P_M]))
    )
    u = np.asarray(Signal(8, 101, 2).prbs_final(cycles=600, ao_max=4), float) + 0.5
    y = lfilter([0, B_RC], [1, -A_RC], u)
    for k, (uk, yk) in enumerate(zip(u, y)):
        worker.prbs_buffer.append_sample(k * 0.01, {"requested": uk, "u": uk, "y": yk})
    rho, _ = worker._design()
    np.testing.assert_allclose(rho, IDEAL_RHO, atol=1e-6)


def test_nidaq_simulated_cycle_follows_the_reference_model(ni_dialog):
    cfg = nidaq_config(
        ni_dialog(True),
        pn=np.array([0, B_RC]),
        pd=np.array([1, -A_RC]),
        numM=[0, 1 - P_M],
        denM=[1, -P_M],
        beta=BETA,
        cycles=601,
    )
    worker = Worker(cfg)
    results = []
    worker.finished.connect(results.append)
    worker.run()
    np.testing.assert_allclose(results[0]["rho"], IDEAL_RHO, atol=1e-6)
    data = results[0]["data"]
    y, r = data["measurement"], data["reference"]
    # The plant keeps the state the collection left. From there, u(k) computed from y(k) drives y(k+1).
    from pydaq.data_driven_control import DataDrivenController

    controller, expected = DataDrivenController(results[0]["rho"], BETA), [y[0]]
    for rk in r[:-1]:
        u = np.clip(controller.update(rk - expected[-1]), cfg["umin"], cfg["umax"])
        expected.append(A_RC * expected[-1] + B_RC * u)
    np.testing.assert_allclose(y, expected, atol=1e-6)


def test_reference_model_columns_fit_long_coefficients(qtbot):
    editor = VectorTableInput([1] * 8)
    qtbot.addWidget(editor)
    editor.resize(280, 110)
    editor.show()
    cell = editor.table.item(0, 2)
    cell.setText("-0.123456789012345")
    text_width = editor.table.fontMetrics().horizontalAdvance(cell.text())
    qtbot.waitUntil(lambda: editor.table.columnWidth(2) > text_width)


@pytest.mark.parametrize("dialog_type", [ArduinoDialog, NidaqDialog])
def test_controller_result_has_room_for_rho(qtbot, dialog_type):
    window = dialog_type()
    qtbot.addWidget(window)
    window.tabs.setCurrentWidget(window.tab_control)
    window.show()
    qtbot.waitUntil(lambda: window.edit_rho.height() >= 48)


def test_rho_vector_wraps_in_the_arduino_control_tab(qtbot):
    from PySide6.QtWidgets import QPlainTextEdit

    from pydaq.pydaq_global import PYDAQ_Global_GUI

    main = PYDAQ_Global_GUI()
    qtbot.addWidget(main)
    window = ArduinoDialog(main)
    qtbot.addWidget(window)
    window.tabs.setCurrentWidget(window.tab_control)
    rho = np.array(
        [1.5410680228, -1.3459185441, 0.1003240906, -0.0094011484, 0.0034505935, -0.0071081708]
    )
    window._designed((rho, 1531, 0.1))
    window.show()
    assert isinstance(window.edit_rho, QPlainTextEdit)
    values = np.fromstring(window.edit_rho.toPlainText().strip("[]").replace(",", " "), sep=" ")
    np.testing.assert_allclose(values, rho)
    qtbot.waitUntil(lambda: window.edit_rho.document().firstBlock().layout().lineCount() > 1)
    assert window.edit_rho.isReadOnly()
    assert window.edit_rho.verticalScrollBar().maximum() == 0


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_auto_prbs_runs_exact_period_in_ddc_simulation(
    dialog, ni_dialog, qtbot, monkeypatch, tmp_path, board
):
    from pydaq.guis import prbs_designer

    monkeypatch.setattr(prbs_designer, "ask_prbs_timing_suggestion", lambda *a, **k: "suggested")
    if board == "arduino":
        window = dialog
        window.check_board("arduino", "COM1", ["D9"], ["A0"], None, True)
        get_config, run = window._cfg, finish
    else:
        window = ni_dialog(True)
        get_config, run = window.cfg, finish_nidaq
    window.spin_ts.setValue(0.05)
    window.spin_collection_time.setValue(10)
    window.spin_l.setValue(5)
    window.spin_vmin.setValue(0)
    window.spin_vmax.setValue(1)
    window.spin_umin.setValue(0)
    window.spin_umax.setValue(5)
    original = get_config()["cycles"]
    window.auto_prbs.setChecked(True)
    assert not window.spin_prbs_bits.isEnabled()
    assert not window.spin_var_tb.isEnabled()

    cfg = get_config()
    plan = window.prbs_selection.plan
    assert cfg["cycles"] == plan.samples <= original

    summary = next(
        label
        for label in window.group_prbs.findChildren(QLabel)
        if label.text().startswith("Auto PRBS")
    )
    assert not summary.isHidden()
    combo = window.excitation_combo
    combo.setCurrentIndex(combo.findData("chirp"))
    assert summary.isHidden()
    combo.setCurrentIndex(combo.findData("prbs"))
    assert not summary.isHidden()

    result = run(window, qtbot)
    assert result["rho"] is not None
    data = result.get("data", result)
    assert len(data["collection_time"]) == window.prbs_selection.plan.samples
    assert result["prbs_design"]["recorded_samples"] == window.prbs_selection.plan.samples
    saved = window.save_data(tmp_path)
    assert saved.parent == tmp_path and saved.name.startswith("data_driven_control_")
    assert [f.name for f in saved.glob("*.json")] == ["timing.json"]
    import json

    assert "prbs_design" in json.loads((saved / "timing.json").read_text())

    window.auto_prbs.setChecked(False)
    assert window.spin_prbs_bits.isEnabled()
    assert window.spin_var_tb.isEnabled()
    assert window.prbs_selection is None
    window.spin_collection_time.setValue(4)
    assert get_config()["cycles"] == 81


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_ddc_collects_the_confirmed_aprbs(dialog, ni_dialog, qtbot, monkeypatch, tmp_path, board):
    from pydaq.guis.excitation_editor import _ExcitationEditor

    if board == "arduino":
        window = dialog
        window.check_board("arduino", "COM1", ["D9"], ["A0"], None, True)
        get_config, run = window._cfg, finish
    else:
        window = ni_dialog(True)
        get_config, run = window.cfg, finish_nidaq
    window.spin_ts.setValue(0.02)
    window.spin_collection_time.setValue(5)
    window.spin_l.setValue(5)
    window.spin_umin.setValue(0)
    window.spin_umax.setValue(5)
    combo = window.excitation_combo
    combo.setCurrentIndex(combo.findData("aprbs"))
    monkeypatch.setattr(
        _ExcitationEditor, "exec", lambda editor: editor.apply.click() or editor.result()
    )
    window.configure_excitation.click()

    cfg = get_config()
    result = run(window, qtbot)
    assert cfg["excitation_kind"] == "aprbs"
    expected = cfg["excitation_waveform"].values
    np.testing.assert_array_equal(result["data"]["requested_prbs"], expected)
    assert len(result["data"]["collection_time"]) == len(expected)
    assert result["excitation"]["kind"] == "aprbs"
    saved = window.save_data(tmp_path)
    assert saved.parent == tmp_path and saved.name.startswith("data_driven_control_")
    assert [f.name for f in saved.glob("*.json")] == ["timing.json"]
    import json

    assert json.loads((saved / "timing.json").read_text())["excitation"]["kind"] == "aprbs"
    table = np.loadtxt(saved / "excitation.dat")
    np.testing.assert_array_equal(table[:, 1], expected)
    assert not (saved / "prbs.dat").exists()


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_excitation_drives_the_complete_simulated_cycle_under_a_common_budget(
    dialog, ni_dialog, qtbot, excitation_case, board
):
    kind, settings = excitation_case
    if board == "arduino":
        window = dialog
        window.check_board("arduino", "COM1", ["D9"], ["A0"], None, True)
        window._incoming.update(numerator="[0, 0.2]", denominator="[1, -0.8]")
        run = finish
    else:
        window = ni_dialog(True)
        window.cfg0.update(pn="[0, 0.2]", pd="[1, -0.8]")
        window.edit_beta.setPlainText(str(BETA))
        window.edit_num_M.setText(str(NUM_M))
        window.edit_den_M.setText(str(DEN_M))
        run = finish_nidaq
    window.spin_ts.setValue(0.04)
    window.spin_collection_time.setValue(8)
    window.spin_control_time.setValue(2)
    window.spin_l.setValue(10)
    window.spin_vmin.setValue(0.5)
    window.spin_vmax.setValue(4.5)
    window.spin_prbs_bits.setValue(5)
    window.spin_prbs_seed.setValue(101)
    window.spin_var_tb.setValue(2)
    window.spin_umin.setValue(0)
    window.spin_umax.setValue(5)
    window.spin_setpoint.setValue(2.5)
    window.excitation_settings[kind] = settings
    combo = window.excitation_combo
    combo.setCurrentIndex(combo.findData(kind))

    result = run(window, qtbot)
    data = result["data"]
    samples = len(data["collection_time"])
    assert 0 < samples <= 201
    assert np.all(
        (0.5 <= np.asarray(data["collection_input"]))
        & (np.asarray(data["collection_input"]) <= 4.5)
    )
    if kind != "prbs":
        assert result["excitation"]["recorded_samples"] == samples
        np.testing.assert_array_equal(data["collection_input"], data["requested_prbs"])
    assert result.get("rho") is not None, result.get("error") or window.label_status.text()
    assert len(data["control_time"]) == 51
    tracking_rmse = float(
        np.sqrt(np.mean((np.asarray(data["measurement"]) - data["reference"]) ** 2))
    )
    assert tracking_rmse < 0.8
    print(f"BENCH DDC {board} {kind} {samples} {tracking_rmse:.6f}")


def test_ddc_vector_import_checks_headers_and_supports_legacy_spaces(tmp_path):
    load = arduino_tab.load_vector_file
    with pytest.raises(ValueError, match="path for y cannot be empty"):
        load(" ", "y")
    data = tmp_path / "measurement.dat"
    data.write_text("# time_s measurement_v\n0 1\n.1 3\n")
    with pytest.raises(ValueError, match="setpoint_v"):
        load(str(data), "r")
    np.testing.assert_array_equal(load(str(data), "y"), [1, 3])
    data.write_text("1 2 3\n")
    np.testing.assert_array_equal(load(str(data), "u"), [1, 2, 3])


@pytest.mark.parametrize("text", ["", "[([1],"])
def test_incomplete_beta_edits_cannot_be_used_for_design(tab, monkeypatch, text):
    monkeypatch.setattr(tab, "plainTextEdit_beta", SimpleNamespace(toPlainText=lambda: text))
    with pytest.raises(ValueError, match="beta"):
        tab.read_beta_from_ui()


@pytest.mark.parametrize(
    "index,previous,stamp,reason",
    [
        (0, [(0, 50)], 10000, "Unconfirmed"),
        (1, [], 10000, "Unconfirmed"),
        (1, [(0, 50)], 20000, "deadline"),
    ],
)
def test_arduino_final_frame_must_confirm_each_output_on_time(
    dialog, monkeypatch, index, previous, stamp, reason
):
    worker = ExperimentWorker(config(dialog, Ts=0.01))
    worker.clock = SimpleNamespace(confirmed=True, events=previous.copy(), tick_us=1)
    for t in (0.0, 0.01):
        worker.prbs_buffer.append_sample(t, {"requested": 1.0, "u": 1.0, "y": 1.0})
    monkeypatch.setattr(
        worker, "_read_frame", lambda: SimpleNamespace(applied=index, applied_us=stamp)
    )
    commands = []
    monkeypatch.setattr(worker, "_send_only", commands.append)
    with pytest.raises(RuntimeError, match=reason):
        worker._confirm_polled_collection()
    assert not worker.clock.confirmed
    assert commands == [worker.cfg["safe"]]


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("kind", ["aprbs", "prbs"])
def test_controller_rejects_incomplete_record_and_reports_actual_size(
    board, kind, request, clock, monkeypatch
):
    from pydaq.utils.excitation import generate_excitation
    from pydaq.utils.prbs_design import PRBSSelection, design_prbs

    if board == "arduino":
        cfg = config(request.getfixturevalue("dialog"), simulate=True)
        worker = ExperimentWorker(cfg)
        monkeypatch.setattr(worker, "_wait", lambda t: setattr(clock, "now", t))
    else:
        cfg = nidaq_config(request.getfixturevalue("ni_dialog")(True))
        worker = Worker(cfg)
        monkeypatch.setattr(worker, "wait", lambda t: setattr(clock, "now", t))

    cfg.update(Ts=0.01, l=5, cycles=124)
    if kind == "aprbs":
        parameters = dict(low=0.0, high=2.0, base=1.0, min_hold=0.02, max_hold=0.05, seed=13)
        waveform = generate_excitation("aprbs", 123, 0.01, **parameters)
        cfg.update(
            excitation_kind=kind, excitation_parameters=parameters, excitation_waveform=waveform
        )
        expected = "complete excitation"
    else:
        plan = design_prbs(0.2, 0.65, 0.01, 3.0)
        assert plan.samples == cfg["cycles"]
        cfg["prbs_selection"] = PRBSSelection(plan, 0.2, 0.65, "Entered dynamics")
        append = worker.prbs_buffer.append_sample
        monkeypatch.setattr(
            worker.prbs_buffer,
            "append_sample",
            lambda t, data: append(t, data) if t < 1.225 else None,
        )
        expected = "complete PRBS period"

    messages, results = [], []
    worker.error.connect(messages.append)
    worker.finished.connect(results.append)
    worker.run()
    assert expected in messages[0]
    (result,) = results
    assert result.get("rho") is None and not len(result["data"]["control_time"])
    metadata = result["excitation" if kind == "aprbs" else "prbs_design"]
    assert metadata["recorded_samples"] == len(result["data"]["collection_time"]) == 123


@pytest.mark.parametrize("stop_at", ["collection", "design", "control", "invalid"])
def test_ni_ddc_never_starts_or_resumes_control_after_interruption(
    ni_dialog, monkeypatch, clock, stop_at
):
    from pydaq.data_driven_control import DataDrivenControl

    cfg = nidaq_config(
        ni_dialog(True),
        pn=np.array([0, B_RC]),
        pd=np.array([1, -A_RC]),
        numM=[0, 1 - P_M],
        denM=[1, -P_M],
        beta=BETA,
        cycles=601,
    )
    worker = Worker(cfg)
    states, results = [], []
    worker.state.connect(states.append)
    worker.finished.connect(results.append)
    monkeypatch.setattr(worker, "wait", lambda t: setattr(clock, "now", t))
    if stop_at == "collection":
        worker.sample.connect(lambda sample: worker.halt() if sample[0] == cfg["cycles"] else None)
    elif stop_at == "design":
        worker.designed.connect(lambda data: worker.halt())
    elif stop_at == "control":
        worker.ctl.connect(lambda data: worker.halt())
    else:
        monkeypatch.setattr(
            DataDrivenControl, "tune_ncbt_open_loop", lambda *a, **kw: [np.nan] * len(BETA)
        )
    worker.run()
    (result,) = results
    assert len(result["data"]["collection_time"]) == cfg["cycles"]
    assert ("CONTROLLING" in states) == (stop_at == "control")
    assert len(result["data"]["control_time"]) == int(stop_at == "control")
    if stop_at == "invalid":
        assert result["state"] == "FAILED" and "non-finite" in result["error"]
        assert result["rho"] is None
    else:
        assert result["state"] == "STOPPED" and not result["error"]


def test_ni_ddc_refresh_preserves_physical_channel_pair(ni_dialog):
    dialog = ni_dialog(False)
    dialog.combo_ao.setCurrentIndex(1)
    dialog.combo_ai.setCurrentIndex(1)
    before = dialog.cfg()
    assert before["ai"].endswith("ai1") and before["ao"].endswith("ao1")
    dialog.refresh()
    after = dialog.cfg()
    for name in ("device", "ai", "ao", "terminal"):
        assert after[name] == before[name]


def test_ddc_arduino_auto_design_checks_pwm_and_restores_manual_duration(dialog, monkeypatch):
    from pydaq.guis import prbs_designer

    monkeypatch.setattr(prbs_designer, "ask_prbs_timing_suggestion", lambda *a, **k: "keep")
    dialog.spin_ts.setValue(0.05)
    dialog.spin_collection_time.setValue(10.0)
    dialog.spin_l.setValue(5)
    dialog.spin_umin.setValue(0.0)
    dialog.spin_umax.setValue(5.0)
    dialog.spin_vmin.setValue(0.0)
    dialog.spin_vmax.setValue(1.0)
    manual = config(dialog)
    dialog.auto_prbs.setChecked(True)
    assert dialog._cfg()["cycles"] == manual["cycles"]
    dialog.spin_umax.setValue(0.5)
    with pytest.raises(ValueError, match="control limits"):
        dialog._cfg()
    dialog.spin_umax.setValue(5.0)
    dialog.auto_prbs.setChecked(False)
    assert dialog.prbs_selection is None
    assert dialog._cfg()["cycles"] == manual["cycles"]


@pytest.mark.parametrize("choice", ["suggested", "keep", "cancel"])
def test_ddc_auto_prbs_offers_timing_suggestion_when_collection_is_short(
    dialog, monkeypatch, choice
):
    from pydaq.guis import prbs_designer

    dialog.edit_beta.setPlainText(repr(BETA))
    dialog.spin_l.setValue(15)
    dialog.spin_ts.setValue(0.05)
    dialog.spin_collection_time.setValue(1.5)
    dialog.spin_umin.setValue(0.0)
    dialog.spin_umax.setValue(5.0)
    dialog.spin_vmin.setValue(0.0)
    dialog.spin_vmax.setValue(1.0)
    dialog.auto_prbs.setChecked(True)
    asked = []
    monkeypatch.setattr(
        prbs_designer, "ask_prbs_timing_suggestion", lambda *a, **k: (asked.append(a), choice)[1]
    )

    if choice == "cancel":
        with pytest.raises(ValueError, match="cancelled"):
            dialog._cfg()
        assert len(asked) == 1
    else:
        cfg = dialog._cfg()
        assert len(asked) == 1
        if choice == "suggested":
            assert dialog.spin_ts.value() < 0.05 or dialog.spin_collection_time.value() > 1.5
            assert cfg["cycles"] == dialog.prbs_selection.plan.samples
        else:
            assert dialog.spin_collection_time.value() == pytest.approx(1.5)
            assert cfg["cycles"] <= 31


def test_simulation_uses_model_time_independent_of_host_pacing(dialog, monkeypatch):
    from pydaq.utils.excitation import generate_excitation

    wave = generate_excitation(
        "ternary", 80, 0.01, low=0.0, middle=2.0, high=4.0, hold=0.02, seed=10
    )
    worker = ExperimentWorker(
        config(
            dialog,
            simulate=True,
            cycles=80,
            Ts=0.01,
            excitation_waveform=wave,
            plant_num=[0, 0.2],
            plant_den=[1, -0.8],
            control_time=0.1,
        )
    )
    monkeypatch.setattr(worker, "_wait", lambda target: None)
    worker._collect()
    worker._control(SimpleNamespace(update=lambda error: 1.0))
    for buffer in (worker.prbs_buffer, worker.control_buffer):
        times, _ = buffer.snapshot()
        np.testing.assert_allclose(times, np.arange(len(times)) * 0.01)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_ddc_prbs_uses_configure_signal_dialog_and_unified_excitation_tab(
    dialog, ni_dialog, qtbot, monkeypatch, board
):
    window = dialog if board == "arduino" else ni_dialog(True)
    window.show()
    qtbot.waitUntil(window.isVisible)

    assert window.excitation_combo.currentData() == "prbs"
    assert window.tabs.tabText(window.tabs.indexOf(window.tab_prbs)) == "01 Excitation collection"
    assert window.group_prbs.title() == "Excitation"
    assert window.configure_excitation.isVisible()
    assert window.spin_prbs_bits.parentWidget() is not window.group_prbs
    assert window.auto_prbs.parentWidget() is not window.group_prbs

    opened = []

    def inspect_prbs_dialog(self):
        opened.append(self)
        self.show()
        qtbot.waitUntil(self.isVisible)
        assert window.auto_prbs.height() >= window.auto_prbs.sizeHint().height()
        assert window.auto_prbs.width() >= window.auto_prbs.sizeHint().width()
        window.auto_prbs.setChecked(True)
        assert not window.spin_prbs_bits.isEnabled()
        assert not window.spin_var_tb.isEnabled()
        self.hide()
        return 1

    monkeypatch.setattr(window.prbs_dialog, "exec", lambda: inspect_prbs_dialog(window.prbs_dialog))
    window.configure_excitation.click()
    assert opened == [window.prbs_dialog]
