"""PID and LQR tabs, with their dialogs, against the simulated hardware."""

import numpy as np
import pytest
from fakes import Plant, first_order

from pydaq.guis import (
    lqr_control_arduino_widget,
    lqr_control_nidaq_widget,
    pid_control_arduino_widget,
    pid_control_nidaq_widget,
)

PID = {
    "arduino": (pid_control_arduino_widget, "PID_Control_Arduino_Widget"),
    "nidaq": (pid_control_nidaq_widget, "PID_Control_NIDAQ_Widget"),
}
LQR = {
    "arduino": (lqr_control_arduino_widget, "LQRControl_Arduino_Widget"),
    "nidaq": (lqr_control_nidaq_widget, "LQRControl_NIDAQ_Widget"),
}


def build(table, board, qtbot):
    module, name = table[board]
    widget = getattr(module, name)()
    qtbot.addWidget(widget)
    return widget


def press(widget, group, button_id=-2):
    getattr(widget, group).button(button_id).click()


# --- PID ---------------------------------------------------------------------


@pytest.fixture
def pid(qtbot, monkeypatch, arduino, nidaq, tmp_path):
    """Tab plus a list with the dialogs it opened. Loops run in real time, 10 ms per sample."""

    def make(board, during=None):
        arduino.plant = first_order(a=0.5, pin=0, ch=0)
        nidaq.plant = first_order(a=0.5, pin=0, ch=0)
        widget = build(PID, board, qtbot)
        widget.path_line_edit.setText(str(tmp_path))
        widget.doubleSpinBox_period.setValue(0.01)
        widget.doubleSpinBox_setpoint.setValue(2)
        widget.opened = []
        widget.received = []
        widget.signals.returned.connect(widget.received.append)

        def run_dialog(dialog):
            qtbot.waitUntil(lambda: dialog.buffer.count > 5, timeout=5000)
            widget.opened.append(dialog)
            if during:
                during(dialog)
            dialog.go_back()

        monkeypatch.setattr(PID[board][0].PID_Control_Window_Dialog, "exec", run_dialog)
        return widget

    return make


@pytest.mark.parametrize("simulate", [False, True], ids=["hardware", "simulated"])
@pytest.mark.parametrize("board", PID)
def test_pid_session(pid, errors, load, board, simulate, tmp_path):
    widget = pid(board)
    if simulate:
        press(widget, "simulate_radio_group")
    widget.comboBox_type.setCurrentIndex(3)
    widget.doubleSpinBox_kp.setValue(0.4)
    widget.doubleSpinBox_ki.setValue(0.2)
    widget.pushButton_start.clicked.emit()
    dialog = widget.opened[0]
    assert not errors and (dialog.kp, dialog.ki, dialog.index) == (0.4, 0.2, 3)
    from pydaq.pid_control import PIDControl

    (result,) = widget.received
    assert isinstance(result, PIDControl) and result is dialog.pid
    assert set(result.data) == {"output", "error", "setpoint", "control"}
    assert len(result.time_var) == len(result.data["control"]) == dialog.buffer.count
    assert dialog.buffer.count >= 6
    np.testing.assert_allclose(load("time.dat"), result.time_var)
    for name, key in (
        ("measurement", "output"),
        ("control_action", "control"),
        ("tracking_error", "error"),
        ("setpoint", "setpoint"),
    ):
        np.testing.assert_allclose(load(f"{name}.dat"), result.data[key])
    from pathlib import Path

    folder = Path(result.path)
    assert folder.parent == tmp_path and folder.name.startswith("pid_control_")
    assert [f.name for f in folder.glob("*.json")] == ["timing.json"]
    assert not any(
        (folder / name).exists()
        for name in (
            "output.dat",
            "controls.dat",
            "error.dat",
            "control_time.dat",
            "measurement_time.dat",
        )
    )
    if simulate:
        import json

        assert json.loads((folder / "timing.json").read_text())["source"] == "simulation"
    assert widget.doubleSpinBox_setpoint.value() == 2


def test_dialog_applies_new_parameters_and_pauses(pid, qtbot):
    def tune(dialog):
        dialog.comboBox_TypeDialog.setCurrentIndex(3)
        dialog.doubleSpinBox_KpDialog.setValue(0.7)
        dialog.doubleSpinBox_SetpointDialog.setValue(1)
        dialog.doubleSpinBox_DisturbeDialog.setValue(0.1)
        dialog.apply_parameters()
        assert (dialog.pid.Kp, dialog.pid.setpoint, dialog.pid.disturbe) == (0.7, 1, 0.1)
        previous = dialog.control_thread
        dialog.stopstart()
        assert dialog.pushButton_startstop.text() == "Start"
        dialog.stopstart()
        samples = dialog.buffer.count
        qtbot.waitUntil(lambda: dialog.buffer.count > samples)
        assert (
            dialog.control_thread.is_alive() and not previous.is_alive()
        )  # only one loop uses the board
        for kind in (0, 1, 2):
            dialog.comboBox_TypeDialog.setCurrentIndex(kind)
            dialog.apply_parameters()

    widget = pid("arduino", during=tune)
    widget.pushButton_start.clicked.emit()
    assert widget.doubleSpinBox_setpoint.value() == 1 and widget.comboBox_type.currentIndex() == 2


def test_closing_the_pid_dialog_releases_the_port(pid, arduino):
    widget = pid("arduino")
    widget.pushButton_start.clicked.emit()
    stop = arduino.sent[-1]  # "0" or "9:0": outputs off
    assert stop.rsplit(":", 1)[-1] == "0" and not arduino.is_open


def test_closing_the_pid_dialog_turns_off_nidaq(pid, nidaq):
    widget = pid("nidaq")
    widget.pushButton_start.clicked.emit()
    assert nidaq.written[-1] == 0 and nidaq.closed == 2


def test_zero_proportional_gain_is_kept(pid):
    widget = pid("arduino")
    widget.comboBox_type.setCurrentIndex(1)
    widget.doubleSpinBox_kp.setValue(0)
    widget.doubleSpinBox_ki.setValue(0.5)
    widget.pushButton_start.clicked.emit()
    assert widget.opened[0].kp == 0


@pytest.mark.parametrize("problem", ["no port", "wrong firmware", "empty path"])
def test_pid_problems_are_reported(pid, arduino, errors, problem):
    widget = pid("arduino")
    if problem == "no port":
        widget.comboBox_arduino.clear()
    if problem == "empty path":
        widget.path_line_edit.setText("")
    arduino.frame = b"hello\n" if problem == "wrong firmware" else None
    with pytest.warns(UserWarning):
        widget.pushButton_start.clicked.emit()
    assert errors and not widget.opened


def test_pid_nidaq_without_driver(pid, no_driver, qtbot, errors):
    widget = pid("nidaq")
    with qtbot.capture_exceptions() as raised:
        widget.pushButton_start.clicked.emit()
    assert not raised and "NI-DAQmx" in errors[0]


@pytest.mark.parametrize("board", PID)
def test_pid_rejected_sample_period_reports_error_without_opening_session(
    pid, board, arduino, nidaq, errors, monkeypatch
):
    from pydaq import pid_control

    widget = pid(board)
    widget.doubleSpinBox_period.setValue(0.00005)
    if board == "arduino":
        monkeypatch.setattr("pydaq.utils.arduino_schedule.supported", lambda *args: True)
    else:

        def reject(*args, **kwargs):
            raise ValueError("NI-DAQ rejected this sample period")

        monkeypatch.setattr(pid_control, "SingleSampleIO", reject)
    with pytest.warns(UserWarning, match="Error starting control"):
        widget.pushButton_start.clicked.emit()
    assert not widget.opened and not widget.received
    assert ("100 µs" if board == "arduino" else "NI-DAQ rejected this sample period") in errors[0]
    assert not arduino.is_open
    if board == "nidaq":
        assert nidaq.closed == 2


def test_pid_stops_and_reports_successive_deadline_misses(pid, qtbot, arduino, errors, monkeypatch):
    from pydaq.pid_control import PIDControl
    from pydaq.utils.arduino_schedule import DeadlineMissed

    missed = []

    def miss(controller):
        missed.append(controller.period)
        if len(missed) <= 3:
            raise DeadlineMissed("Arduino deadline missed")
        raise RuntimeError("Unexpected retry after three consecutive misses")

    def run_dialog(dialog):
        qtbot.waitUntil(lambda: bool(errors))
        assert not dialog.pushButton_startstop.isEnabled()
        assert dialog.buffer.count == 0
        dialog.go_back()

    widget = pid("arduino")
    monkeypatch.setattr(PIDControl, "update_plot_arduino", miss)
    monkeypatch.setattr(PID["arduino"][0].PID_Control_Window_Dialog, "exec", run_dialog)
    with pytest.warns(UserWarning, match="deadline"):
        widget.pushButton_start.clicked.emit()
    assert len(missed) == 3 and "Increase the sample period" in errors[0]
    assert not arduino.is_open


@pytest.mark.parametrize("board", PID)
def test_pid_form_follows_the_options(qtbot, tmp_path, board):
    widget = build(PID, board, qtbot)
    enabled = [(True, False, False), (True, True, False), (True, False, True), (True, True, True)]
    for index, expected in enumerate(enabled):
        widget.comboBox_type.setCurrentIndex(index)
        boxes = (widget.doubleSpinBox_kp, widget.doubleSpinBox_ki, widget.doubleSpinBox_kd)
        assert tuple(b.isEnabled() for b in boxes) == expected
    assert widget.image_layout.count() == 1  # the equation is replaced, not stacked
    for index, custom_unit in ((0, False), (1, False), (2, True)):
        widget.comboBox_setpoint.setCurrentIndex(index)
        assert widget.widget_unit.isVisibleTo(widget) is custom_unit
        widget.getunit()
    assert widget.unit == widget.lineEdit_unit.text()
    widget.path_folder_browse.released.emit()
    assert widget.path_line_edit.text() != ""


# --- LQR ---------------------------------------------------------------------

SCALAR = {
    "A": np.array([[0.9]]),
    "B": np.array([[0.5]]),
    "C": np.array([[1.0]]),
    "D": np.array([[0.0]]),
    "Q": np.eye(1),
    "R": np.eye(1),
    "n": 1,
    "m": 1,
}
REFERENCE = {"X": np.array([[2.0]]), "U": np.array([[0.4]])}


@pytest.fixture
def lqr(qtbot, arduino, nidaq, clock, tmp_path):
    def make(board, matrices=SCALAR, reference=REFERENCE, duration=3):
        arduino.plant = Plant(0.9, 0.5, inputs=(3,))
        nidaq.plant = Plant(0.9, 0.5, inputs=(0,))
        widget = build(LQR, board, qtbot)
        widget.path_line_edit.setText(str(tmp_path))
        widget.Ts_in.setValue(0.1)
        widget.sesh_dur_in.setValue(duration)
        if matrices:
            widget.update_values(matrices)
        if reference:
            widget.update_reference_values(reference)
            widget.yes_reference_radio.blockSignals(True)
            widget.yes_reference_radio.setChecked(True)
            widget.yes_reference_radio.blockSignals(False)
        widget.received = []
        widget.signals.returned.connect(widget.received.append)
        return widget

    return make


def start(widget):
    widget.start_lqr_control.released.emit()


@pytest.mark.parametrize("plot", [None, "yes_rt_plot_radio", "yes_ate_plot_radio"])
@pytest.mark.parametrize("board", LQR)
def test_lqr_on_hardware(lqr, errors, load, board, plot):
    widget = lqr(board)
    if plot:
        getattr(widget, plot).setChecked(True)
    start(widget)
    assert not errors and len(widget.received) == 1
    assert load("states.dat")[-1] == pytest.approx(2, abs=0.1)


def test_arduino_lqr_reports_worker_period_rejection(lqr, errors, arduino, monkeypatch):
    from pydaq.lqr_control import LQRControl

    def reject(*args, **kwargs):
        raise ValueError("The board rejected the requested sample period")

    monkeypatch.setattr(LQRControl, "_board_time", reject)
    widget = lqr("arduino")
    widget.Ts_in.setValue(0.00005)
    with pytest.warns(UserWarning, match="rejected the requested sample period"):
        start(widget)
    assert "rejected the requested sample period" in errors[0]
    assert not widget.received and not arduino.is_open


@pytest.mark.parametrize("reference", [REFERENCE, None], ids=["tracking", "regulation"])
@pytest.mark.parametrize("board", LQR)
def test_lqr_simulation(lqr, errors, load, arduino, nidaq, board, reference):
    widget = lqr(board, reference=reference)
    press(widget, "simulate_radio_group")
    start(widget)
    assert not errors and nothing_sent(arduino, nidaq)
    assert load("states.dat")[-1] == pytest.approx(2 if reference else 0, abs=0.01)


def nothing_sent(arduino, nidaq):
    return not nidaq.written and not arduino.sent


def no_axis(widget):
    widget.yes_ate_plot_radio.setChecked(True)
    for box in ("chk_plot_y", "chk_plot_x", "chk_plot_e", "chk_plot_u"):
        getattr(widget, box).setChecked(False)


def short_session(widget):
    widget.update_reference_values({**REFERENCE, "is_trajectory": True, "steps": 10})
    widget.sesh_dur_in.setValue(7)


def two_states(widget):
    widget.A, widget.B = np.eye(2), np.ones((2, 1))


def wrong_reference(widget):
    widget.X_ref = np.zeros((1, 3))


@pytest.mark.parametrize(
    "setup, message",
    [
        (lambda w: setattr(w, "A", None), "Matrices"),
        (lambda w: w.path_line_edit.setText(""), "Missing configuration"),
        (lambda w: setattr(w, "X_ref", None), "Missing configuration"),
        (no_axis, "Missing configuration"),
        (short_session, "Trajectory File Mismatch"),
        (two_states, "Dimension mismatch"),
        (wrong_reference, "Dimension mismatch"),
    ],
    ids=["no-matrices", "no-path", "no-reference", "no-axis", "trajectory", "states", "reference"],
)
@pytest.mark.parametrize("board", LQR)
def test_lqr_problems_are_reported(lqr, arduino, nidaq, errors, board, setup, message):
    widget = lqr(board)
    setup(widget)
    with pytest.warns(UserWarning):
        start(widget)
    assert message in errors[0] and nothing_sent(arduino, nidaq)


def test_lqr_wrong_firmware(lqr, arduino, errors):
    widget = lqr("arduino")
    arduino.frame = b"hello\n"
    with pytest.warns(UserWarning):
        start(widget)
    assert "Firmware not detected" in errors[0]


def test_lqr_nidaq_without_driver(lqr, no_driver, qtbot, errors):
    widget = lqr("nidaq")
    with qtbot.capture_exceptions() as raised:
        start(widget)
    assert not raised and "NI-DAQmx" in errors[0]


# Keep the LQR fixture's virtual clock out of the real-time PID plot thread.
def test_pid_arduino_uses_port_device(pid, equal_boards):
    widget = pid("arduino")
    widget.comboBox_arduino.setCurrentIndex(1)
    equal_boards.insert(0, equal_boards[0])  # another board plugged in after the scan
    widget.pushButton_start.clicked.emit()
    assert widget.com_port == "/dev/ttyACM2"


def test_lqr_arduino_uses_port_device(lqr, equal_boards, arduino):
    widget = lqr("arduino")
    widget.device_combo.setCurrentIndex(1)
    equal_boards.insert(0, equal_boards[0])
    start(widget)
    assert arduino.port == "/dev/ttyACM2"


@pytest.mark.parametrize("board", LQR)
def test_matrices_window_round_trip(lqr, board):
    widget = lqr(board, matrices=None, reference=None)
    widget.insert_matrices.released.emit()
    window = widget.Matrices
    window.spin_states.setValue(3)
    window.spin_inputs.setValue(1)
    window.tableA.item(0, 0).setText("0,5")  # decimal comma is accepted
    window.tableB.item(2, 0).setText("abc")  # anything else reads as zero
    window.select_button.click()
    assert widget.A.shape == (3, 3) and widget.B.shape == (3, 1) and widget.R.shape == (1, 1)
    assert (
        widget.A[0, 0] == 0.5
        and widget.B[2, 0] == 0
        and (widget.n_states, widget.n_inputs) == (3, 1)
    )
    widget.insert_matrices.released.emit()
    assert widget.Matrices.tableA.item(0, 0).text() == "0.5"


@pytest.mark.parametrize("board", LQR)
def test_reference_needs_matrices_first(lqr, errors, board):
    widget = lqr(board, matrices=None, reference=None)
    widget.yes_reference_radio.setChecked(True)
    assert "define the LQR Matrices" in errors[0] and widget.no_reference_radio.isChecked()


@pytest.mark.parametrize("board", LQR)
def test_reference_window_from_tables(lqr, board):
    widget = lqr(board, reference=None)
    widget.yes_reference_radio.setChecked(True)
    widget.RefWindow.tableX.item(0, 0).setText("3")
    widget.RefWindow.select_button.click()
    np.testing.assert_array_equal(widget.X_ref, [[3]])
    assert widget.is_trajectory is False
    widget.openReferenceWindow()
    assert widget.RefWindow.tableX.item(0, 0).text() == "3.0"


@pytest.mark.parametrize("board", LQR)
def test_reference_window_from_files(lqr, errors, tmp_path, monkeypatch, load, board):
    np.savetxt(tmp_path / "x.dat", [1, 1, 2, 2])
    np.savetxt(tmp_path / "u.dat", [0.2, 0.2, 0.4, 0.4])
    widget = lqr(board, reference=None)
    widget.yes_reference_radio.setChecked(True)
    window = widget.RefWindow
    window.tabWidget_refs.setCurrentIndex(1)
    window.path_x_ref.setText(str(tmp_path / "x.dat"))
    window.path_u_eq.setText(str(tmp_path / "u.dat"))
    window.select_button.click()
    assert widget.is_trajectory and widget.trajectory_steps == 4
    assert widget.sesh_dur_in.value() == pytest.approx(0.4)
    widget.Ts_in.setValue(0.5)
    assert widget.sesh_dur_in.value() == pytest.approx(2)
    press(widget, "simulate_radio_group")
    start(widget)
    assert not errors and len(load("states.dat")) == 5


@pytest.mark.parametrize(
    "x_path, message", [("", "reference file path"), ("x2.dat", "columns do not match")]
)
def test_reference_file_problems(lqr, errors, tmp_path, x_path, message):
    np.savetxt(tmp_path / "x2.dat", [[1, 2]])
    widget = lqr("arduino", reference=None)
    widget.yes_reference_radio.setChecked(True)
    window = widget.RefWindow
    window.tabWidget_refs.setCurrentIndex(1)
    window.path_x_ref.setText(str(tmp_path / x_path) if x_path else "")
    with pytest.warns(UserWarning, match="Reference Configuration"):
        window.select_button.click()
    assert message in errors[0] and widget.X_ref is None


@pytest.mark.parametrize("board", LQR)
def test_lqr_form_follows_the_options(lqr, board, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    widget = lqr(board)
    widget.show()
    press(widget, "simulate_radio_group")
    assert not widget.ai_channel_combo.isVisibleTo(widget) and widget.widget_axes.isVisibleTo(
        widget
    )
    press(widget, "simulate_radio_group", -3)
    widget.no_reference_radio.setChecked(True)
    assert widget.ai_channel_combo.isVisibleTo(widget) and not widget.widget_axes.isVisibleTo(
        widget
    )
    widget.yes_rt_plot_radio.setChecked(True)
    assert widget.label_warning.isVisibleTo(widget) and widget.widget_axes.isVisibleTo(widget)
    widget.path_folder_browse.released.emit()
    widget.reload_devices.released.emit()
    widget.ai_actions[1].setChecked(True)
    assert len(widget.get_selected_ai()) == 2 and len(widget.get_selected_ao()) == 1
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("some.dat", ""))
    widget.openReferenceWindow()
    widget.RefWindow.btn_browse_x.click()
    widget.RefWindow.btn_browse_u.click()
    assert widget.RefWindow.path_x_ref.text() == widget.RefWindow.path_u_eq.text() == "some.dat"


def test_pydaq_global_connects_lqr_returned_signals(qtbot, arduino, nidaq):
    """PYDAQ_Global_GUI must forward LQR Arduino and NI-DAQ returned signals to fetched_object (B70)."""
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    sentinel_ard = object()
    sentinel_ni = object()
    window.lqr_arduino_placeholder.signals.returned.emit(sentinel_ard)
    assert window.fetched_object is sentinel_ard
    window.lqr_nidaq_placeholder.signals.returned.emit(sentinel_ni)
    assert window.fetched_object is sentinel_ni


def test_pid_dialog_apply_parameters_guards_none_pid_and_joins_threads(qtbot):
    """apply_parameters must guard self.pid is None and go_back must join worker threads (B75)."""
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    dialog.pid = None
    dialog.apply_parameters()

    dialog.check_board("arduino", "COM1", ["D9"], ["A0"], None, True)
    dialog.set_parameters(
        1.0, 0.5, 0.0, 1, "1", "s+1", 2.0, "Voltage (V)", "1*x", "1*x", 0.05, "", False
    )
    assert not hasattr(dialog, "plot_thread") and not hasattr(dialog, "save_thread")
    assert dialog.plot_timer.isActive()
    thread = dialog.control_thread
    dialog.go_back()
    assert not thread.is_alive() and not dialog.plot_timer.isActive()


@pytest.mark.parametrize("board", PID)
def test_pid_start_uses_edited_spinboxes_without_clicking_confirm(pid, errors, monkeypatch, board):
    """Editing Kp/Ki/Kd spinboxes and clicking Start without Confirm must pass the new gains (B76)."""
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    widget = pid(board)
    seen = {}
    monkeypatch.setattr(PID_Control_Window_Dialog, "exec", lambda self: None)

    def spy_set(self, kp, ki, kd, *args, **kwargs):
        seen["gains"] = (kp, ki, kd)

    monkeypatch.setattr(PID_Control_Window_Dialog, "set_parameters", spy_set)
    press(widget, "simulate_radio_group")
    widget.comboBox_type.setCurrentIndex(3)  # PID (all 3 enabled)
    widget.doubleSpinBox_kp.setValue(4.25)
    widget.doubleSpinBox_ki.setValue(1.75)
    widget.doubleSpinBox_kd.setValue(0.35)
    widget.pushButton_start.click()
    assert not errors and seen["gains"] == pytest.approx((4.25, 1.75, 0.35))


def test_old_firmware_blocks_pid_before_opening_dialog(pid, arduino, errors):
    arduino.timing_supported = False
    widget = pid("arduino")
    widget.pushButton_start.clicked.emit()
    assert not widget.opened and "upload the firmware" in errors[0] and not arduino.is_open
    assert not any(m.startswith("P:") for m in arduino.sent)


def test_ni_pid_keeps_pause_in_read_clock(pid, qtbot, tmp_path, load):
    import json

    def pause(dialog):
        dialog.stopstart()
        dialog.control_thread.join(1)
        count = dialog.buffer.count
        qtbot.wait(80)
        dialog.stopstart()
        qtbot.waitUntil(lambda: dialog.buffer.count > count + 2)

    widget = pid("nidaq", during=pause)
    widget.pushButton_start.clicked.emit()
    times = load("time.dat")
    assert np.all(np.diff(times) > 0) and max(np.diff(times)) >= 0.08
    assert np.all(load("control_write_time.dat") >= times)
    folder = next(p for p in tmp_path.iterdir() if p.is_dir() and p.name.startswith("pid_control_"))
    assert json.loads((folder / "timing.json").read_text())["pauses"] == 1


def test_arduino_pid_saves_confirmed_write_times_once(pid, tmp_path):
    import json

    def set_confirmed_events(dialog):
        dialog.stopstart()
        dialog.control_thread.join(1)
        dialog.pid.timing.host_events = []
        dialog.pid.timing.events = [(1, 12345)]

    widget = pid("arduino", during=set_confirmed_events)
    widget.pushButton_start.clicked.emit()
    folder = next(p for p in tmp_path.iterdir() if p.is_dir() and p.name.startswith("pid_control_"))
    timing = json.loads((folder / "timing.json").read_text())
    assert timing["output_events_us"] == [[1, 12345]]
    assert not (folder / "control_write_time.dat").exists()


@pytest.fixture
def tuning(qtbot):
    from types import SimpleNamespace

    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    dialog.doubleSpinBox_KiDialog.setEnabled(True)
    dialog.doubleSpinBox_KiDialog.setValue(0.5)
    dialog.pid = SimpleNamespace(Kp=1.0, Ki=0.5, Kd=0.0, integral=4.0, setpoint=0.0, disturbe=0.0)
    return dialog


def test_setpoint_and_disturbance_keep_the_integral_action(tuning):
    tuning.doubleSpinBox_SetpointDialog.setValue(3)
    tuning.doubleSpinBox_DisturbeDialog.setValue(0.2)
    tuning.apply_parameters()
    assert tuning.pid.integral == 4.0


def test_new_ki_keeps_the_integral_action_without_a_jump(tuning):
    tuning.doubleSpinBox_KiDialog.setValue(2.0)
    tuning.apply_parameters()
    assert tuning.pid.Ki * tuning.pid.integral == pytest.approx(0.5 * 4.0)


@pytest.mark.parametrize("start,change", [(0.5, "zero"), (0.5, "off"), (0.0, "on")])
def test_integral_restarts_when_the_integral_action_appears_or_disappears(tuning, start, change):
    tuning.pid.Ki = start
    tuning.doubleSpinBox_KiDialog.setValue({"zero": 0.0, "off": 0.5, "on": 1.0}[change])
    tuning.doubleSpinBox_KiDialog.setEnabled(change != "off")
    tuning.apply_parameters()
    assert tuning.pid.integral == 0.0


def test_every_experiment_tab_returns_its_result_to_the_caller(qtbot, arduino, nidaq):
    """pydaq.gui() returns what the last session produced, whatever the operation."""
    from pydaq.guis.workbench import OPERATIONS
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    for op in OPERATIONS:
        for name in op.forms:
            sentinel = object()
            getattr(window, name).signals.returned.emit(sentinel)
            assert window.fetched_object is sentinel, name


def test_pid_dialog_plots_the_control_action_and_flags_saturation(qtbot):
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    dialog.simulate, dialog.board = False, "arduino"
    for k, u in enumerate([1.0, 5.0]):
        dialog.buffer.append_sample(
            k * 0.1, {"output": 0.0, "error": 1.0, "setpoint": 1.0, "control": u}
        )
    dialog._update_plot_gui_safe()
    assert list(dialog.plot_widget.curve("control").getData()[1]) == [1.0, 5.0]
    assert "at the upper limit" in dialog.saturation.text() and "50%" in dialog.saturation.text()
    dialog.buffer.append_sample(0.2, {"output": 0.0, "error": 1.0, "setpoint": 1.0, "control": 2.0})
    dialog._update_plot_gui_safe()
    assert "within 0–5 V" in dialog.saturation.text() and "33%" in dialog.saturation.text()
    dialog.simulate = True
    dialog.buffer.append_sample(0.3, {"output": 0.0, "error": 1.0, "setpoint": 1.0, "control": 9.0})
    dialog._update_plot_gui_safe()
    assert dialog.saturation.isHidden()


@pytest.mark.parametrize(
    "board, port, outputs, inputs",
    [
        ("arduino", "COM1", ["D9"], ["A0"]),
        ("nidaq", "Dev1", ["ao0"], ["ai0"]),
    ],
)
def test_pid_actions_align_with_fields_without_moving_plot(qtbot, board, port, outputs, inputs):
    from PySide6.QtCore import QPoint

    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog, before_close_func=lambda widget: setattr(widget, "simulate", True))
    dialog.show()
    dialog._show_saturation(np.array([2.5]))
    qtbot.waitUntil(dialog.plot_widget.isVisible)
    qtbot.wait(1)
    plot_geometry = (dialog.plot_widget.mapTo(dialog, QPoint()), dialog.plot_widget.size())
    assert dialog.plot_widget.width() >= dialog.width() * 0.54

    dialog.check_board(board, port, outputs, inputs, None, False)
    for control in (np.array([2.5]), np.array([5.0])):
        dialog._show_saturation(control)
        qtbot.wait(1)
        left = dialog.comboBox_TypeDialog.mapTo(dialog, QPoint()).x()
        button_origin = dialog.pushButton_apply.mapTo(dialog, QPoint())
        label_origin = dialog.saturation.mapTo(dialog, QPoint())
        assert dialog.doubleSpinBox_DisturbeDialog.mapTo(dialog, QPoint()).x() == left
        assert button_origin.x() == label_origin.x() == left
        assert label_origin.y() >= button_origin.y() + dialog.pushButton_apply.height()
        assert (
            dialog.plot_widget.mapTo(dialog, QPoint()),
            dialog.plot_widget.size(),
        ) == plot_geometry


def test_pid_refuses_invalid_period_and_ignores_failure_after_close(qtbot, errors):
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    dialog.period = float("nan")
    with pytest.warns(UserWarning, match="Sample period"):
        assert not dialog.start_control()
    assert "Sample period" in errors[-1] and not dialog.control_running
    dialog.go_back()
    dialog._on_control_failed("late error")
    assert len(errors) == 1 and dialog.control_error is None


@pytest.mark.parametrize("hardware", [True, False])
def test_ni_pid_records_overruns_only_for_late_host_cycles(qtbot, clock, hardware, capsys):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    dialog.simulate = False
    dialog.board = "nidaq"
    dialog.ts = 0.01
    dialog.ao_channels = ["ao0", "ao1"]
    dialog.ni_timing = SimpleNamespace(host_overruns=0)
    dialog.control_times = []
    dialog.control_running = True

    def cycle():
        clock.now += 0.02
        dialog.control_running = False
        return 1.0, 2.0, 3.0, 4.0

    io = SimpleNamespace(hardware=hardware, pause=Mock())
    pid = dialog.pid = SimpleNamespace(
        _io=io,
        update_plot_nidaq=cycle,
        measurement_time=0.001,
        control_time=0.002,
        task_ao=Mock(),
        _close_nidaq_tasks=Mock(),
    )
    if hardware:
        dialog.control_loop_task()
        io.pause.assert_called_once()
    else:
        with pytest.warns(UserWarning, match="exceeded"):
            dialog.control_loop_task()
        io.pause.assert_not_called()
    assert dialog.ni_timing.host_overruns == int(not hardware)
    assert dialog.control_times == [0.002] and dialog.buffer.count == 1
    pid.task_ao.write.side_effect = OSError("lost output")
    dialog.go_back()
    pid.task_ao.write.assert_called_once_with([0.0, 0.0])
    pid._close_nidaq_tasks.assert_called_once()
    assert "lost output" in capsys.readouterr().out


def test_lqr_legacy_column_references_and_decimal_comma_edits(qtbot):
    from pydaq.guis.lqr_reference_widget import Select_LQR_Reference_Widget

    editor = Select_LQR_Reference_Widget(3, 1)
    qtbot.addWidget(editor)
    editor.default_matrices = {"X": np.array([[1.0], [2.0], [3.0]])}
    editor.update_sizes()
    np.testing.assert_array_equal(editor.read_matrix(editor.tableX), [[1.0, 2.0, 3.0]])
    for index, text in enumerate(["1,5", "", "unfinished"]):
        editor.tableX.item(index, 0).setText(text)
    np.testing.assert_array_equal(editor.read_matrix(editor.tableX), [[1.5, 0.0, 0.0]])


def test_lqr_reference_preview_limits_columns_without_truncating_the_trajectory(
    qtbot, tmp_path, monkeypatch, errors
):
    from PySide6.QtWidgets import QFileDialog

    from pydaq.guis.lqr_reference_widget import Select_LQR_Reference_Widget

    editor = Select_LQR_Reference_Widget(4, 1)
    qtbot.addWidget(editor)
    editor.tabWidget_refs.setCurrentIndex(1)
    path = tmp_path / "references.dat"
    trajectory = np.arange(12).reshape(3, 4)
    np.savetxt(path, trajectory)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(path), ""))
    editor.browse_file(editor.path_x_ref)
    assert "First three columns only" in editor.context.text()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: ("", ""))
    editor.browse_file(editor.path_x_ref)
    assert editor.path_x_ref.text() == str(path)
    captured = []
    editor.dataEntered.connect(captured.append)
    path.write_text("broken\n")
    with pytest.warns(UserWarning, match="Reference Configuration Error"):
        editor.send_data()
    assert not captured and "Reference configuration error" in errors[-1]
    np.savetxt(path, trajectory)
    editor.send_data()
    assert captured[0]["is_trajectory"] and captured[0]["steps"] == 3
    np.testing.assert_array_equal(captured[0]["X"], trajectory)


@pytest.mark.parametrize("problem", ["path", "channel", "disconnected"])
def test_ni_pid_invalid_setup_does_not_create_tasks(pid, nidaq, errors, monkeypatch, problem):
    if problem == "disconnected":

        def unplugged(*args):
            raise OSError("Board disconnected")

        monkeypatch.setattr("nidaqmx.system.device.Device", unplugged)

    widget = pid("nidaq")
    if problem == "path":
        widget.yes_save_radio.setChecked(True)
        widget.path_line_edit.clear()
    elif problem == "channel":
        widget.ao_channel_combo.clear()
    else:
        assert not widget.available_ao_channels and not widget.available_ai_channels
        monkeypatch.setattr(pid_control_nidaq_widget, "NIDAQ_AVAILABLE", False)
        widget.update_channels()
    message = "Empty save path" if problem == "path" else "Invalid channel format"
    with pytest.warns(UserWarning, match=message):
        widget.show_graph_window()
    assert message in errors[-1]
    assert not widget.opened and not widget.received and not nidaq.tasks


@pytest.mark.parametrize(
    "problem,reason",
    [
        ("matrix", "Matrix B"),
        ("input", "Reference U_eq"),
        ("port", "COM port"),
        ("handshake", "Firmware not detected"),
    ],
)
def test_arduino_lqr_preflight_never_drives_unverified_outputs(
    lqr, arduino, monkeypatch, errors, problem, reason
):
    from pydaq.lqr_control import LQRControl

    widget = lqr("arduino")
    if problem == "matrix":
        widget.B = np.ones((1, 2))
    elif problem == "input":
        widget.U_eq = np.ones((1, 2))
    elif problem == "port":
        widget.device_combo.clear()
    else:

        def disconnected(controller):
            assert controller.ser.is_open
            raise OSError("lost communication")

        monkeypatch.setattr(LQRControl, "_verify_timed_firmware", disconnected)
    with pytest.warns(UserWarning, match=reason):
        start(widget)
    assert errors and not widget.received and not arduino.is_open and not arduino.duty
