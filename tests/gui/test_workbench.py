"""Desktop workbench contracts, exercised without opening physical devices."""

from types import SimpleNamespace

import pytest
from PySide6 import QtWidgets

from pydaq.guis import gui_helpers as helpers


def test_refresh_never_substitutes_another_port(qtbot, monkeypatch):
    combo = QtWidgets.QComboBox()
    qtbot.addWidget(combo)
    ports = [SimpleNamespace(device=name, description="Uno") for name in ("COM1", "COM2")]
    monkeypatch.setattr(helpers, "list_serial_ports", lambda: ports)
    helpers.update_com_ports_combo(combo)
    combo.setCurrentIndex(1)
    ports.pop()
    helpers.update_com_ports_combo(combo)
    assert combo.currentIndex() == -1


def test_ni_refresh_uses_device_identity(qtbot, monkeypatch):
    combo = QtWidgets.QComboBox()
    qtbot.addWidget(combo)
    devices = [
        SimpleNamespace(name=name, product_type="USB", product_category="DAQ")
        for name in ("Dev1", "Dev2")
    ]
    system = SimpleNamespace(System=SimpleNamespace(local=lambda: SimpleNamespace(devices=devices)))
    form = SimpleNamespace(device_combo=combo, update_channels=lambda: None)
    form._nidaq_info = lambda: helpers.populate_nidaq_info(
        form, True, SimpleNamespace(system=system)
    )
    combo.currentIndexChanged.connect(form.update_channels)
    helpers.reload_nidaq_devices(form)
    assert combo.itemText(0) != combo.itemText(1)
    combo.setCurrentIndex(1)
    devices.reverse()
    helpers.reload_nidaq_devices(form)
    assert form.device_names[combo.currentIndex()] == "Dev2"
    devices.pop(0)
    helpers.reload_nidaq_devices(form)
    assert combo.currentIndex() == -1


def test_capabilities_do_not_depend_on_the_board_name():
    from pydaq.guis.workbench import OPERATIONS, Operation

    inputs_only = {"inputs": ("ai0", "ai1")}
    get, send = OPERATIONS[:2]
    assert not get.blocked(inputs_only)
    assert "outputs" in send.blocked(inputs_only)
    assert "terminal" not in inputs_only and "firmware" not in inputs_only
    assert not Operation("file", "Replay", "Tools", (), ()).blocked({})


@pytest.mark.parametrize("route", [0, 2, 3, 4, 5, 6])
def test_ni_inputs_follow_terminal_without_replacing_a_selection(desk, nidaq, route):
    from nidaqmx.constants import TerminalConfiguration as Terminal

    nidaq.ai_term_cfgs["Dev1/ai1"] = [Terminal.RSE, Terminal.NRSE]
    desk.family.setCurrentIndex(1)
    desk.buttons.button(route).click()
    form = desk.form
    form.reload_devices_handler()
    combo = form.channel_combo if route == 0 else form.ai_channel_combo
    actions_attr = "channel_actions" if route == 0 else "ai_actions"

    def offered():
        if hasattr(form, actions_attr):
            return [a.text() for a in getattr(form, actions_attr)]
        return [combo.itemText(i) for i in range(combo.count())]

    assert offered() == ["Dev1/ai0", "Dev1/ai2", "Dev1/ai3"]
    form.terminal_config_combo.setCurrentText("RSE")
    assert len(offered()) == 4
    if route in (0, 2, 5):
        actions = getattr(form, actions_attr)
        actions[1].setChecked(True)
        actions[0].setChecked(False)
    else:
        combo.setCurrentText("Dev1/ai1")
        form.ao_channel_combo.setCurrentIndex(1)
    form.terminal_config_combo.setCurrentText("NRSE")
    assert combo.currentText() == "Dev1/ai1"
    form.terminal_config_combo.setCurrentText("Diff")
    assert offered() == ["Dev1/ai0", "Dev1/ai2", "Dev1/ai3"]
    assert not combo.currentText()
    assert "Dev1/ai1" in combo.toolTip()
    form.reload_devices_handler()
    assert not combo.currentText()
    if route in (3, 4, 6):
        assert form.ao_channel_combo.currentText() == "Dev1/ao1"
    if route == 0:
        assert not desk.actions.isEnabled()
        form.channel_actions[0].setChecked(True)
        assert desk.actions.isEnabled()


def test_ni_acquisition_rechecks_capabilities_before_creating_tasks(desk, nidaq, errors):
    from nidaqmx.constants import TerminalConfiguration as Terminal

    desk.family.setCurrentIndex(1)
    nidaq.ai_term_cfgs["Dev1/ai0"] = [Terminal.RSE]
    desk.form.start_func_data_acquisition()
    assert not nidaq.tasks and any("Dev1/ai0" in error and "Diff" in error for error in errors)


@pytest.fixture
def desk(qtbot, monkeypatch):
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    window.show()
    return window.workbench


def test_dropdown_backgrounds_under_dark_system_palette(qapp, qtbot):
    from PySide6.QtGui import QColor, QPalette

    from pydaq.pydaq_global import PYDAQ_Global_GUI

    original = qapp.palette()
    dark = QPalette(original)
    for role in (QPalette.Window, QPalette.Base, QPalette.Button):
        dark.setColor(role, QColor("#141618"))
    qapp.setPalette(dark)
    try:
        window = PYDAQ_Global_GUI()
        qtbot.addWidget(window)
        window.show()
        desk = window.workbench
        desk.family.showPopup()
        popup = desk.family.view().window()
        image = popup.grab().toImage()
        desk.family.hidePopup()
        for y in (2, image.height() - 3):
            assert image.pixelColor(image.width() // 2, y).name() in ("#ffffff", "#005e5d")
        menu = desk.form.channel_menu
        menu.popup(desk.form.channel_combo.mapToGlobal(desk.form.channel_combo.rect().bottomLeft()))
        sample = menu.grab().toImage()
        menu.hide()
        assert sample.pixelColor(sample.width() - 5, sample.height() // 2).name() == "#ffffff"
    finally:
        qapp.setPalette(original)


def test_revisit_preserves_form_and_summary(desk, qtbot):
    form = desk.window.get_ino_placeholder
    form.Ts_in.setValue(0.02)
    assert "50 Hz" in desk.summary.text()
    desk.family.setCurrentIndex(1)
    assert desk.form is desk.window.get_nidaq_placeholder
    desk.family.setCurrentIndex(0)
    assert desk.form is form and form.Ts_in.value() == 0.02
    desk.window.resize(800, 540)
    qtbot.waitUntil(desk.summary.isHidden)
    assert form.start_data_acquisition.isVisible()
    assert form.device_combo.isVisible()


def test_all_routes_keep_their_original_controls(desk, qtbot):
    from pydaq.guis.workbench import OPERATIONS

    assert [op.title for op in OPERATIONS] == [
        "Data Acquisition",
        "Signal Generation",
        "Open-Loop Experiment",
        "System Identification",
        "PID Control",
        "LQR Control",
        "Data-Driven Control",
    ]
    tools = [
        button.text()
        for button in desk.rail.widget().findChildren(QtWidgets.QPushButton)
        if button not in desk.buttons.buttons() and button.text()
    ]
    assert tools == [
        "Performance Benchmark",
        "Hardware Setup",
        "Industrial Simulators",
        "Documentation",
    ]
    for width in (1049, 1050):
        desk.window.resize(width, 740)
        assert desk.rail.horizontalScrollBar().maximum() == 0
    for board in range(2):
        desk.family.setCurrentIndex(board)
        for index, op in enumerate(OPERATIONS):
            desk.buttons.button(index).click()
            f = getattr(desk.window, op.forms[board])
            assert desk.form is f
            assert desk.heading.text() == desk.buttons.button(index).text() == op.title
            assert desk.actions.currentWidget().isVisible()
            if op.key in ("get", "send", "step", "model"):
                expected = "Start acquisition" if op.key == "get" else op.title
                assert desk.actions.currentWidget().text() == expected
            assert not any(
                label.isVisible() and label.text() == "Device:"
                for label in f.findChildren(QtWidgets.QLabel)
            )
            ready = op.key not in (
                "lqr",
                "send",
            )  # LQR waits for matrices, Signal Generation for its file
            if hasattr(f, "yes_simulate_radio"):
                f.yes_simulate_radio.click()
                assert desk.actions.isEnabled() == ready
                assert ("Simulation" in desk.status.text()) == ready
                f.no_simulate_radio.click()
            assert f.device_combo.isVisible()
            if board:
                assert desk.actions.isEnabled() == ready


def test_refresh_preserves_multiple_selected_inputs(desk):
    desk.family.setCurrentIndex(1)
    form = desk.form
    form.channel_actions[1].setChecked(True)
    selected = form.get_selected_channels()
    assert len(selected) == 2
    form.reload_devices.click()
    assert form.get_selected_channels() == selected


@pytest.mark.parametrize("board", [0, 1])
def test_workbench_acquisition_once(arduino, nidaq, clock, desk, board, tmp_path, load, errors):
    desk.family.setCurrentIndex(board)
    form = desk.form
    form.Ts_in.setValue(0.1)
    form.sesh_dur_in.setValue(1)
    form.channel_actions[1].setChecked(True)
    form.path_line_edit.setText(str(tmp_path))
    results = []
    form.signals.returned.connect(lambda data: results.append((data, desk.family.isEnabled())))
    form.start_data_acquisition.click()
    assert not errors
    assert results == [(desk.window.fetched_object, False)]
    if not board:
        assert "Verified" in desk.board_setup.text()
        form.reload_devices.click()
        assert "Check firmware" in desk.board_setup.text()
    assert desk.family.isEnabled()
    assert load("data.dat").shape == (11, 2)
    form.no_save_radio.click()
    form.start_data_acquisition.click()
    assert len(results) == 2 and "memory" in desk.status.text()


def test_output_file_and_channels_are_visible_in_summary(desk):
    desk.buttons.button(1).click()
    desk.form.path_line_edit.setText("/tmp/signal.dat")
    assert "signal.dat" in desk.summary.text()
    assert desk.form.channel_combo.accessibleName() == "Output channels"


def test_cancel_filter_keeps_prior_choice(desk, qtbot):
    form = desk.form
    form.yes_radio.click()
    dialog = form.filterWindow
    qtbot.addWidget(dialog)
    dialog.close()
    assert form.no_radio.isChecked()
    form.yes_radio.click()
    dialog = form.filterWindow
    qtbot.addWidget(dialog)
    dialog.type_filter.setCurrentText("IIR")
    dialog.save_button.click()
    assert "IIR" in desk.summary.text()
    form.no_radio.click()
    assert "IIR" not in desk.summary.text()
    form.yes_radio.click()
    qtbot.addWidget(form.filterWindow)
    form.filterWindow.close()
    assert form.no_radio.isChecked()


@pytest.mark.parametrize("route", ["benchmark", "setup"])
def test_tools_reuse_active_window(desk, qtbot, route):
    open_tool = getattr(desk, route)
    open_tool()
    name = "benchmarking" if route == "benchmark" else "firmware_upload"
    tool = getattr(desk.window, name)
    qtbot.addWidget(tool)
    open_tool()
    assert getattr(desk.window, name) is tool
    assert "#007574" in tool.styleSheet()
    tool.close()


def test_pid_actions_remain_outside_scroll_area(qtbot, monkeypatch):
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    dialog.resize(960, 540)
    dialog.show()
    assert not dialog.scrollArea.isAncestorOf(dialog.pushButton_startstop)
    assert not dialog.scrollArea.isAncestorOf(dialog.pushButton_close)
    assert dialog.height() <= 540
    assert dialog.frame_image.x() < dialog.scrollArea.x()
    assert dialog.frame_image.width() > dialog.scrollArea.width()


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_cycle_blocks_restart_until_thread_finishes(qtbot, monkeypatch, board):
    from pydaq.guis.data_driven_control_nidaq_window_dialog import (
        Data_Driven_Control_NIDAQ_Window_Dialog,
    )
    from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog

    cls = (
        Data_Driven_Control_Window_Dialog
        if board == "arduino"
        else Data_Driven_Control_NIDAQ_Window_Dialog
    )
    dialog = cls()
    qtbot.addWidget(dialog)
    dialog.thread = SimpleNamespace(wait=lambda: True, isRunning=lambda: False)
    dialog.button_start.setEnabled(False)
    dialog.check_save.setChecked(False)
    finish = dialog._finished
    finish({})
    assert not dialog.button_start.isEnabled()
    dialog._thread_finished()
    assert dialog.button_start.isEnabled()


def test_control_summary_tracks_mode_and_live_values(desk):
    desk.buttons.button(4).click()
    f = desk.form
    f.yes_simulate_radio.click()
    f.lineEdit_numerator.setText("1")
    f.lineEdit_denominator.setText("1, 0.2")
    assert "1, 0.2" in desk.summary.text()
    assert "Hardware inactive" in desk.summary.text()
    assert not desk.buttons.button(4).icon().isNull()
    f.no_simulate_radio.click()
    assert "Hardware inactive" not in desk.summary.text()
    desk.buttons.button(5).click()
    assert "Matrices required" in desk.summary.text()
    desk.buttons.button(6).click()
    design = desk.form.findChild(QtWidgets.QLabel, "ddcDesignModel")
    assert "Instrument length: 20" in design.text()
    desk.form.spinBox_l.setValue(19)
    assert "Instrument length: 19" in design.text()


def test_invalid_save_folder_has_actionable_feedback(desk):
    desk.family.setCurrentIndex(1)
    desk.form.yes_save_radio.click()
    desk.form.path_line_edit.clear()
    assert "folder" in desk.status.text()
    assert not desk.actions.isEnabled()
    desk.form.no_save_radio.click()
    assert desk.actions.isEnabled()


def test_ddc_refresh_clears_disconnected_port(desk, monkeypatch):
    from pydaq.guis import data_driven_control_arduino_widget as ddc

    desk.buttons.button(6).click()
    combo = desk.form.comboBox_arduino
    assert combo.currentData()
    monkeypatch.setattr(
        ddc, "list_serial_ports", lambda: [SimpleNamespace(device="COM20", description="Uno")]
    )
    desk.form.reload_devices.click()
    assert combo.currentIndex() == -1
    assert not desk.actions.isEnabled()


def test_active_run_prevents_close_and_reentry(desk, qtbot):
    desk.family.setCurrentIndex(1)
    calls = []

    def run():
        calls.append("running")
        desk.execute(run)
        assert not desk.window.close()
        assert desk.window.isVisible()

    desk.execute(run)
    assert calls == ["running"]
    assert desk.window.close()


@pytest.mark.parametrize("board", [0, 1])
def test_benchmark_waits_for_worker_before_closing(desk, qtbot, board):
    desk.family.setCurrentIndex(board)
    desk.benchmark()
    tool = desk.window.benchmarking
    qtbot.addWidget(tool)
    tool._worker = SimpleNamespace(isRunning=lambda: True, wait=lambda timeout: False)
    try:
        assert not tool.close()
        assert tool.isVisible()
        assert not desk.window.close()
    finally:
        tool._worker = None
    assert tool.close()


def test_live_selectors_do_not_follow_a_replacement_device(monkeypatch, qtbot, nidaq):
    from pydaq.guis.data_driven_control_nidaq_window_dialog import (
        Data_Driven_Control_NIDAQ_Window_Dialog,
    )
    from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog

    ar = Data_Driven_Control_Window_Dialog()
    ni = Data_Driven_Control_NIDAQ_Window_Dialog()
    qtbot.addWidget(ar)
    qtbot.addWidget(ni)
    monkeypatch.setattr(
        helpers, "list_serial_ports", lambda: [SimpleNamespace(device="COM8", description="Uno")]
    )
    nidaq.devices[:] = [type(nidaq.devices[0])("Dev8")]
    for _ in range(2):
        ar.refresh_ports()
        ni.refresh()
        assert ar.combo_serial.currentIndex() == -1
        assert ni.combo_device.currentIndex() == -1
        assert not ni.combo_ao.currentText()


def test_sampling_ruler_tracks_requested_period_and_rejects_zero(desk):
    desk.family.setCurrentIndex(1)
    desk.form.Ts_in.setValue(0.01)
    assert "100 ms" in desk.summary.text()
    desk.form.Ts_in.setValue(0)
    assert not desk.actions.isEnabled()
    assert "period" in desk.status.text()
    assert "100 ms" not in desk.summary.text()


def test_controller_configuration_is_distinct_from_start(desk, qtbot):
    desk.window.resize(1366, 768)
    for board in (0, 1):
        desk.family.setCurrentIndex(board)
        desk.buttons.button(4).click()
        desk.form.yes_simulate_radio.click()
        assert desk.form.pushButton_confirm.isHidden()
        assert "simulation" in desk.actions.currentWidget().text().lower()
        assert desk.form.label_type.buddy() is desk.form.comboBox_type
        desk.buttons.button(5).click()
        assert desk.form.insert_matrices.text() == "Edit matrices"
        desk.buttons.button(6).click()
        assert desk.form.pushButton_confirm.text() == "Estimate controller"


def test_board_setup_displays_the_actual_target(desk, qtbot):
    desk.setup()
    editor = desk.window.firmware_upload
    qtbot.addWidget(editor)
    editor.board_combo.setCurrentIndex(3)
    assert "Old Bootloader" in editor.context.text()
    qtbot.waitUntil(
        lambda: editor.board_combo.palette().window().color().name() == "#ffffff", timeout=1000
    )
    assert editor.device_combo.currentData() in editor.context.text()


def test_editor_actions_stay_visible_and_report_matrix_location(qtbot):
    from pydaq.guis.lqr_matrices_widget import Select_LQR_Matrices_Widget

    editor = Select_LQR_Matrices_Widget()
    qtbot.addWidget(editor)
    editor.resize(900, 510)
    editor.show()
    editor.tableB.item(1, 1).setText("")
    assert "B[2, 2]" in editor.context.text()
    assert not editor.editor_scroll.isAncestorOf(editor.select_button)
    assert editor.select_button.isVisible()
    editor.tableB.item(1, 1).setText("0,01")
    assert "B[2, 2]" not in editor.context.text()


def test_cancel_prbs_does_not_apply_changes(desk, monkeypatch):
    from pydaq.guis.prbs_config_widget import PRBSConfig_W

    def cancel(dialog):
        dialog.ui.prbs_bits_in.setValue(9)
        dialog.cancel_button.click()
        return dialog.result()

    desk.buttons.button(3).click()
    before = desk.form.signal_bits
    monkeypatch.setattr(PRBSConfig_W, "exec", cancel)
    desk.form.open_sig_config()
    assert desk.form.signal_bits == before


def test_error_details_are_selectable_and_not_the_close_button(qtbot, desk):
    from pydaq.guis.error_window_gui import Error_window

    dialog = Error_window()
    qtbot.addWidget(dialog)
    message = "No device selected. " * 40
    dialog.ui.confirm.setText(message)
    dialog.show()
    assert dialog.details.toPlainText() == message
    assert contrast(dialog.details.palette().text(), dialog.details.palette().base()) >= 7
    assert dialog.palette().window().color().lightnessF() < 0.93
    assert dialog.dismiss.isVisible()
    assert dialog.width() < 900
    dialog.dismiss.click()
    assert not dialog.isVisible()


def test_model_equation_is_readable_and_scrollable(monkeypatch, qtbot):
    from pydaq.guis import realtime_plot as plots

    monkeypatch.setattr(plots._TrackedMainWindow, "show_blocking", lambda self: None)
    win = plots.show_equation_window(["y"] * 40, ["<i>y</i>"] * 40)
    qtbot.addWidget(win)
    win.show()
    assert isinstance(win.centralWidget(), QtWidgets.QScrollArea)
    assert win.centralWidget().verticalScrollBar().maximum() > 0


@pytest.mark.parametrize("board", [0, 1])
def test_ncbt_summary_tracks_invalid_and_repaired_coefficients(desk, board):
    desk.family.setCurrentIndex(board)
    desk.buttons.button(6).click()
    form = desk.form
    form.yes_simulate_radio.click()
    for table in (form.lineEdit_numerator.table, form.plainTextEdit_beta.num_table):
        item = table.item(0, 0)
        original = item.text()
        item.setText("invalid")
        assert "coefficient" in desk.status.text().lower()
        assert not desk.actions.isEnabled()
        item.setText(original)
        assert desk.actions.isEnabled()


def test_lqr_start_waits_for_matrices(desk, qtbot):
    desk.buttons.button(5).click()
    f = desk.form
    f.yes_simulate_radio.click()
    assert not desk.actions.isEnabled()
    assert desk.status.text() == "Define the system and LQR matrices."
    f.insert_matrices.click()
    qtbot.waitUntil(f.Matrices.isVisible)
    f.Matrices.select_button.click()
    assert f.A is not None and desk.actions.isEnabled()
    assert "Simulation" in desk.status.text()


def test_lqr_summary_distinguishes_free_and_pwm_simulation(desk):
    desk.buttons.button(5).click()
    f = desk.form
    f.yes_simulate_radio.click()
    f.Free_radio.click()
    assert "Free output" in desk.summary.text()
    f.Arduino_PWM_radio.click()
    assert "PWM (0–5 V)" in desk.summary.text()
    f.no_simulate_radio.click()
    assert "PWM (0–5 V)" not in desk.summary.text()


def test_lqr_file_review_uses_selected_dimensions_without_applying(qtbot, tmp_path):
    from pydaq.guis.lqr_reference_widget import Select_LQR_Reference_Widget

    editor = Select_LQR_Reference_Widget(2, 1)
    qtbot.addWidget(editor)
    editor.tabWidget_refs.setCurrentIndex(1)
    states = tmp_path / "states.dat"
    inputs = tmp_path / "inputs.dat"
    editor.path_x_ref.setText(str(states))
    with qtbot.assertNotEmitted(editor.dataEntered):
        for data, expected in [("1 2", "Fixed"), ("1", "expected 2"), ("1 2\n3 4", "2 rows")]:
            states.write_text(data)
            editor.path_x_ref.editingFinished.emit()
            assert expected in editor.context.text()
        inputs.write_text("1\n2\n3")
        editor.path_u_eq.setText(str(inputs))
        editor.path_u_eq.editingFinished.emit()
        assert "Different trajectory lengths" in editor.context.text()
        editor.tabWidget_refs.setCurrentIndex(0)
        assert "Different trajectory lengths" not in editor.context.text()


def test_chebyshev_disabled_fields_keep_the_workbench_palette(qtbot, desk):
    from pydaq.guis.digital_filters_nidaq_widget import Digital_Filters_NIDAQ_Widget

    editor = Digital_Filters_NIDAQ_Widget()
    qtbot.addWidget(editor)
    editor.show()
    editor.type_filter.setCurrentText("IIR")
    for name, field in [("Chebyshev Type I", editor.rs), ("Chebyshev Type II", editor.rp)]:
        editor.designbox_iir.setCurrentText(name)
        assert not field.isEnabled()
        assert field.palette().base().color().lightnessF() < 0.9
        assert contrast(field.palette().text(), field.palette().base()) >= 4.5


@pytest.mark.parametrize("board", [0, 1])
def test_control_sections_and_active_pid_terms(desk, board):
    desk.family.setCurrentIndex(board)
    for index, section in [(5, "System and reference"), (6, "Session"), (4, "Controller gains")]:
        desk.buttons.button(index).click()
        assert section in [
            label.text() for label in desk.form.findChildren(QtWidgets.QLabel, "section")
        ]
    f = desk.form
    f.comboBox_type.setCurrentText("PI")
    f.doubleSpinBox_ki.setValue(0.72)
    assert "0.72/s" in desk.summary.text()
    f.comboBox_type.setCurrentText("PD")
    assert "0.72/s" not in desk.summary.text()


def test_cycle_navigation_identifies_board_and_current_stage(qtbot, desk):
    from pydaq.guis.data_driven_control_nidaq_window_dialog import (
        Data_Driven_Control_NIDAQ_Window_Dialog,
    )
    from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog

    for cls, board in [
        (Data_Driven_Control_Window_Dialog, "Arduino"),
        (Data_Driven_Control_NIDAQ_Window_Dialog, "NI-DAQ"),
    ]:
        dialog = cls()
        qtbot.addWidget(dialog)
        assert board in dialog.cycle_heading.text()
        assert dialog.tabs.count() == 2
        assert dialog.tab_prbs.isAncestorOf(dialog.group_limits)
        assert dialog.tab_control.isAncestorOf(dialog.group_result)
        change = getattr(dialog, "_state", None) or dialog.state
        for index, state in [(0, "COLLECTING"), (0, "DESIGNING"), (1, "CONTROLLING")]:
            change(state)
            assert dialog.tabs.currentIndex() == index
            assert dialog.tabs.tabText(index).startswith(f"0{index + 1}")
            if state == "DESIGNING":
                assert "Estimating controller" in dialog.label_status.text()


def test_firmware_progress_keeps_target_and_current_phase(desk, qtbot, monkeypatch):
    from pydaq.guis.firmware_arduino_widget import FirmwareUploadWorker

    monkeypatch.setattr(FirmwareUploadWorker, "start", lambda self: None)
    monkeypatch.setattr(QtWidgets.QMessageBox, "critical", lambda *args: None)
    desk.setup()
    editor = desk.window.firmware_upload
    qtbot.addWidget(editor)
    editor.start_upload()
    editor.worker.status_update.emit("Compiling PyDAQ firmware...")
    assert "Compiling" in editor.context.text()
    assert editor.device_combo.currentData() in editor.context.text()
    assert not editor.device_combo.isEnabled()
    editor.upload_finished(False, "Test error")
    assert "Upload failed" in editor.context.text()
    assert editor.device_combo.isEnabled()


@pytest.mark.parametrize("board", [0, 1])
@pytest.mark.parametrize("kind", ["FIR", "IIR"])
def test_filter_preview_uses_session_period_and_discards_invalid_curve(desk, board, kind):
    import numpy as np
    from scipy.signal import butter, firwin, freqz

    desk.family.setCurrentIndex(board)
    f = desk.form
    f.Ts_in.setValue(0.01)
    f.yes_radio.click()
    editor = f.filterWindow
    editor.type_filter.setCurrentText(kind)
    if kind == "FIR":
        editor.design_box.setCurrentText("Hamming")
        editor.type_box.setCurrentText("lowpass")
        editor.order_fir.setText("20")
        cutoff = editor.cutoff_fir
        b, a = firwin(21, 10, fs=100, window="hamming"), 1
    else:
        editor.designbox_iir.setCurrentText("Butterworth")
        editor.typebox_iir.setCurrentText("lowpass")
        editor.order_iir.setText("2")
        cutoff = editor.cutoff_iir
        b, a = butter(2, 10, fs=100)
    cutoff.setText("10")
    curve = editor.response._curves["gain"]
    phase_curve = editor.response._curves["phase"]
    x, y = curve.getOriginalDataset()
    x_phase, phase = phase_curve.getOriginalDataset()
    _, expected = freqz(b, a, worN=x, fs=100)
    np.testing.assert_allclose(y, abs(expected), atol=1e-10)
    valid_phase = np.isfinite(phase)
    np.testing.assert_allclose(x_phase[valid_phase], x)
    np.testing.assert_allclose(phase[valid_phase], np.angle(expected, deg=True), atol=1e-8)
    if kind == "FIR":
        assert not valid_phase.all()
        assert np.all(np.abs(np.diff(phase)) <= 180, where=np.isfinite(np.diff(phase)))
    cutoff.setText("51")
    assert curve.getData()[0] is None
    assert phase_curve.getData()[0] is None
    assert "50 Hz" in editor.context.text()
    editor.enable_preview(0.005)
    assert editor.response._curves["phase"] is phase_curve
    assert phase_curve.getOriginalDataset()[0][-1] > 99
    editor.cancel_button.click()
    assert f.filter is None


def test_summary_tracks_device_recovery_save_path_and_timing(desk):
    f = desk.form
    f.device_combo.setCurrentIndex(-1)
    assert "Refresh" in desk.summary.text()
    f.device_combo.setCurrentIndex(0)
    assert f.yes_rt_plot_radio.isChecked() and f.label_warning.isVisible()
    assert "Real-time" in f.label_warning.text()
    desk.family.setCurrentIndex(1)
    desk.buttons.button(2).click()
    desk.form.step_range_min_in.setValue(3)
    desk.form.step_range_max_in.setValue(1)
    assert "3 → 1 V" in desk.summary.text()
    desk.buttons.button(3).click()
    assert desk.form.estimator in desk.summary.text()
    desk.buttons.button(6).click()
    desk.form.lineEdit_u_data_path.setText("drive.dat")
    desk.form.lineEdit_y_data_path.clear()
    assert "Missing y" in desk.summary.text()
    desk.form.lineEdit_y_data_path.setText("response.dat")
    assert "Missing y" not in desk.summary.text()
    desk.form.lineEdit_y_data_path.clear()
    desk.form.lineEdit_u_data_path.setText("prbs.dat")
    assert "PRBS file selected · Format checked on estimation" in desk.summary.text()
    assert "Missing y" not in desk.summary.text()


def test_short_spectrum_explains_recovery_in_the_gui(desk, errors):
    f = desk.form
    f.fr = True
    f.filter = "FIR"
    result = SimpleNamespace(
        channels=["A0"], time_var={"A0": [0.0]}, data={"A0": [1]}, data_filtered={"A0": [1]}
    )
    helpers.plot_frequency_response(f, data_acquisition_obj=result)
    assert errors and "two samples" in errors[-1]


@pytest.mark.parametrize("board", [0, 1])
def test_pid_equation_updates_in_place_from_controller_gains(desk, board):
    desk.family.setCurrentIndex(board)
    desk.buttons.button(4).click()
    f = desk.form
    equation = f.image_layout.itemAt(0).widget()
    assert f.frame_equation.parentWidget() is f.widget_top
    assert "middot;" in equation.text()
    for index, terms in enumerate(((), ("&int;",), ("d/d",), ("&int;", "d/d"))):
        f.comboBox_type.setCurrentIndex(index)
        f.doubleSpinBox_ki.setValue(2)
        f.doubleSpinBox_kd.setValue(3)
        assert tuple(term for term in ("&int;", "d/d") if term in equation.text()) == terms
    f.doubleSpinBox_kp.setValue(4.5)
    assert "4.50" in equation.text()
    f.update_values(7.25, 8.5, 0, 1, 2)
    assert "7.25" in equation.text() and "8.50" in equation.text()
    assert "d/d" not in equation.text()
    assert f.image_layout.count() == 1 and f.image_layout.itemAt(0).widget() is equation


def test_command_preview_distinguishes_physical_output_and_prediction(desk):
    desk.buttons.button(1).click()
    assert "2.5 V" in desk.summary.text()
    desk.family.setCurrentIndex(1)
    assert "2.5 V" not in desk.summary.text()
    desk.buttons.button(2).click()
    f = desk.form
    f.step_range_min_in.setValue(4)
    f.step_range_max_in.setValue(1)
    f.sesh_dur_in.setValue(8)
    f.step_on_s_in.setValue(2)
    preview = desk.forms.currentWidget().findChild(QtWidgets.QLabel, "stepPreview")
    assert preview.accessibleName() == "Requested step: 4 → 1 V at 2 s"
    assert not preview.pixmap().isNull()
    step = preview.pixmap().toImage()
    assert all(step.pixelColor(50, y).name() == "#005452" for y in (35, 36, 37))
    f.step_on_s_in.setValue(9)
    assert "outside" in preview.text()
    desk.buttons.button(3).click()
    assert "Validation" in desk.summary.text()


def test_reference_preview_aligns_series_and_clears_on_edit(qtbot, tmp_path):
    from pydaq.guis.lqr_reference_widget import Select_LQR_Reference_Widget

    editor = Select_LQR_Reference_Widget(2, 1)
    qtbot.addWidget(editor)
    editor.tabWidget_refs.setCurrentIndex(1)
    for name, field, data in [
        ("x", editor.path_x_ref, "1 2\n3 4"),
        ("u", editor.path_u_eq, "5\n6"),
    ]:
        p = tmp_path / name
        p.write_text(data)
        field.setText(str(p))
    editor.review_files()
    assert "3" in editor.context.text() and "6" in editor.context.text()
    editor.path_x_ref.clear()
    assert editor.context.text() == editor.reference_help


def test_no_physical_output_is_not_treated_as_a_channel_name(desk):
    desk.buttons.button(1).click()
    desk.family.setCurrentIndex(1)
    f = desk.form
    f.channel_actions = []
    f.available_channels = []
    f.channel_combo.lineEdit().setText("No analog output available")
    assert not desk.actions.isEnabled()
    assert "No physical outputs" in desk.status.text()


def test_cycle_summary_counts_each_phase_and_only_reports_actual_saves(qtbot, tmp_path):
    import numpy as np

    from pydaq.guis.data_driven_control_nidaq_window_dialog import (
        Data_Driven_Control_NIDAQ_Window_Dialog,
    )
    from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog

    for cls in (Data_Driven_Control_Window_Dialog, Data_Driven_Control_NIDAQ_Window_Dialog):
        dialog = cls()
        qtbot.addWidget(dialog)
        finish = dialog._finished
        folder = tmp_path / cls.__name__
        dialog.edit_path.setText(str(folder))
        dialog.check_save.setChecked(False)
        assert all(
            widget.isHidden()
            for widget in (dialog.check_save, dialog.edit_path, dialog.button_browse)
        )
        assert dialog.cycle_recording.text() == "Save data off"
        result = {
            "data": {
                "collection_time": [0, 1, 2],
                "collection_input": [1, 3, 1],
                "collection_output": [0, 1, 2],
                "control_time": [0.01],
                "reference": [2.5],
                "measurement": [2],
                "control_action": [3],
            }
        }
        finish(result)
        assert "Collection 3" in dialog.cycle_summary.text()
        assert "Control 1" in dialog.cycle_summary.text()
        assert "Memory only" in dialog.cycle_summary.text()
        assert not folder.exists()
        dialog.check_save.setChecked(True)
        assert str(folder) in dialog.cycle_recording.text()
        finish(result)
        assert "Saved" in dialog.cycle_summary.text()
        saved = next(
            p for p in folder.iterdir() if p.is_dir() and p.name.startswith("data_driven_control_")
        )
        np.testing.assert_array_equal(
            np.loadtxt(saved / "prbs.dat"), [[0, 1, 0], [1, 3, 1], [2, 1, 2]]
        )
        np.testing.assert_array_equal(np.loadtxt(saved / "measurement.dat"), [2.5, 2])
        assert np.loadtxt(saved / "time.dat") == 0.01
        assert np.loadtxt(saved / "control_action.dat") == 3


def test_decimal_point_in_all_routes_and_dialogs_under_portuguese_locale(qtbot):
    from PySide6.QtCore import QLocale

    from pydaq.guis.data_driven_control_nidaq_window_dialog import (
        Data_Driven_Control_NIDAQ_Window_Dialog,
    )
    from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog
    from pydaq.guis.realtime_plot import RealtimePlotWidget
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    previous = QLocale()
    try:
        QLocale.setDefault(QLocale("pt_BR"))
        window = PYDAQ_Global_GUI()
        qtbot.addWidget(window)
        window.show()
        workbench = window.workbench
        for board in (0, 1):
            workbench.family.setCurrentIndex(board)
            for index in range(7):
                workbench.buttons.button(index).click()
                fields = workbench.forms.currentWidget().findChildren(QtWidgets.QDoubleSpinBox)
                assert fields
                for field in fields:
                    assert field.locale().decimalPoint() == ".", (board, index, field.objectName())
                    assert "," not in field.text()
            workbench.buttons.button(0).click()
            period = workbench.form.Ts_in
            period.setValue(0.125)
            assert "0.125" in period.text()
            assert period.valueFromText("0.125") == 0.125
        for cls in (
            PID_Control_Window_Dialog,
            Data_Driven_Control_Window_Dialog,
            Data_Driven_Control_NIDAQ_Window_Dialog,
            RealtimePlotWidget,
        ):
            widget = cls()
            qtbot.addWidget(widget)
            assert widget.locale().decimalPoint() == "."
            for field in widget.findChildren(QtWidgets.QDoubleSpinBox):
                assert field.locale().decimalPoint() == "."
        assert QLocale().decimalPoint() == ","
    finally:
        QLocale.setDefault(previous)


def test_decimal_point_in_numeric_cells_and_filters(desk, qtbot):
    from pydaq.guis.lqr_matrices_widget import Select_LQR_Matrices_Widget
    from pydaq.guis.lqr_reference_widget import Select_LQR_Reference_Widget

    desk.form.yes_radio.click()
    editor = desk.form.filterWindow
    editor.cutoff_fir.setText("0,125")
    assert editor.cutoff_fir.text() == "0.125"
    editor.cancel_button.click()
    matrices = Select_LQR_Matrices_Widget(simulate=True)
    reference = Select_LQR_Reference_Widget()
    qtbot.addWidget(matrices)
    qtbot.addWidget(reference)
    desk.buttons.button(6).click()
    f = desk.form
    for table in (
        matrices.tableA,
        reference.tableX,
        f.lineEdit_num_M.table,
        f.plainTextEdit_beta.num_table,
    ):
        table.item(0, 0).setText("-0,25")
        assert table.item(0, 0).text() == "-0.25"
    f.lineEdit_num_M.setText("[1.25, 0.5]")
    assert f.lineEdit_num_M.values() == [1.25, 0.5]
    f.path_line_edit.setText("Test, 1")
    assert f.path_line_edit.text() == "Test, 1"


def test_decimal_comma_cannot_turn_a_fraction_into_a_larger_period(desk, qtbot):
    from PySide6.QtCore import Qt

    field = desk.form.Ts_in
    field.setFocus()
    for text in ("0,125", "0.125", "1,5"):
        field.selectAll()
        qtbot.keyClicks(field, text)
        qtbot.keyClick(field, Qt.Key_Return)
        assert field.value() == float(text.replace(",", "."))
        assert "," not in field.text()
    field.selectAll()
    field.lineEdit().insert("0,125")
    qtbot.keyClick(field, Qt.Key_Return)
    assert field.value() == 0.125


@pytest.mark.parametrize("board", [0, 1])
def test_filter_magnitude_stays_above_grid_in_unscaled_hertz(desk, board):
    desk.family.setCurrentIndex(board)
    desk.form.Ts_in.setValue(0.0001)
    desk.form.yes_radio.click()
    editor = desk.form.filterWindow
    plot = editor.response._panels["filter"]
    for kind in ("FIR", "IIR"):
        editor.type_filter.setCurrentText(kind)
        curve = editor.response._curves["gain"]
        assert curve.opts["pen"].widthF() >= 2.5
        assert curve.opts["pen"].color().lightnessF() < 0.2
        assert curve.curve.opts["antialias"]
        assert not plot.getAxis("bottom").autoSIPrefix
        for side in ("left", "bottom"):
            assert plot.getAxis(side).zValue() < plot.vb.zValue()
    editor.cancel_button.click()


def test_firmware_precheck_applies_to_all_arduino_screens_and_the_selected_port(
    desk, qtbot, monkeypatch
):
    from threading import Event

    from pydaq.guis.firmware_arduino_widget import FirmwareCheckWorker

    ports = [SimpleNamespace(device=p, description="Arduino") for p in ("COM1", "COM2")]
    monkeypatch.setattr(helpers, "list_serial_ports", lambda: ports)
    for form in (desk.form, desk.window.step_ino_placeholder):
        form.reload_devices.click()
    first_reply = Event()
    probes = []

    def run(worker):
        probes.append(worker.port)
        if worker.port == "COM1":
            first_reply.wait(2)
            worker.ready = True

    monkeypatch.setattr(FirmwareCheckWorker, "run", run)
    desk.family.setCurrentIndex(1)
    desk.enable_firmware_precheck()
    qtbot.wait(20)
    assert probes == []
    desk.family.setCurrentIndex(0)
    qtbot.waitUntil(lambda: probes == ["COM1"])
    assert "Checking firmware" in desk.board_setup.text() and not desk.actions.isEnabled()
    try:
        desk.buttons.button(2).click()
        desk.form.device_combo.setCurrentIndex(1)
    finally:
        first_reply.set()
    qtbot.waitUntil(lambda: probes == ["COM1", "COM2"] and desk._firmware_worker is None)
    assert "Check firmware" in desk.board_setup.text()
    for index in range(7):
        desk.buttons.button(index).click()
        desk.form.device_combo.setCurrentIndex(desk.form.device_combo.findData("COM1"))
        assert "Verified" in desk.board_setup.text()
    assert probes == ["COM1", "COM2"]


def test_startup_verification_follows_selected_arduino_across_windows(
    equal_boards, desk, qtbot, monkeypatch
):
    from pydaq.guis.firmware_arduino_widget import FirmwareCheckWorker

    probes = []

    def run(worker):
        probes.append(worker.port)
        worker.ready = True

    monkeypatch.setattr(FirmwareCheckWorker, "run", run)
    port = equal_boards[1].device
    desk.form.device_combo.setCurrentIndex(1)
    desk.enable_firmware_precheck()
    qtbot.waitUntil(lambda: "Verified" in desk.board_setup.text())
    for index in range(1, 7):
        desk.buttons.button(index).click()
        assert desk.form.device_combo.currentData() == port
        assert "Verified" in desk.board_setup.text()
    desk.benchmark()
    tool = desk.window.benchmarking
    qtbot.addWidget(tool)
    assert tool.device_box.currentData() == port
    tool.close()
    desk.setup()
    editor = desk.window.firmware_upload
    qtbot.addWidget(editor)
    assert editor.device_combo.currentData() == port
    assert "verified" in editor.context.text().lower()
    editor.close()
    desk.buttons.button(0).click()
    desk.family.setCurrentIndex(0)
    assert "Verified" in desk.board_setup.text()
    assert probes == [port]


def test_refresh_on_ni_keeps_arduino_precheck(desk, qtbot, monkeypatch):
    from pydaq.guis.firmware_arduino_widget import FirmwareCheckWorker

    monkeypatch.setattr(FirmwareCheckWorker, "run", lambda worker: setattr(worker, "ready", True))
    desk.enable_firmware_precheck()
    qtbot.waitUntil(lambda: "Verified" in desk.board_setup.text())
    desk.family.setCurrentIndex(1)
    desk.form.reload_devices.click()
    desk.family.setCurrentIndex(0)
    assert "Verified" in desk.board_setup.text()


def test_verified_board_connected_after_startup_is_not_replaced_when_unplugged(
    equal_boards, desk, qtbot
):
    port = "/dev/ttyACM3"
    equal_boards.append(SimpleNamespace(device=port, description="Arduino Uno"))
    desk.form.reload_devices.click()
    desk.form.device_combo.setCurrentIndex(desk.form.device_combo.findData(port))
    desk.enable_firmware_precheck()
    desk.firmware_checked(port, True)
    desk.buttons.button(6).click()
    assert desk.form.device_combo.currentData() == port
    assert "Verified" in desk.board_setup.text()
    equal_boards.pop()
    desk.setup()
    editor = desk.window.firmware_upload
    qtbot.addWidget(editor)
    assert editor.device_combo.currentData() is None
    assert "Verified" not in desk.board_setup.text()


def test_summary_opens_setup_on_exact_port_and_expires_verification(desk, qtbot, monkeypatch):
    ports = [SimpleNamespace(device=p, description="Uno") for p in ("COM1", "COM2")]
    monkeypatch.setattr(helpers, "list_serial_ports", lambda: ports)
    f = desk.form
    f.reload_devices.click()
    f.device_combo.setCurrentIndex(1)
    assert desk.board_setup.isVisible()
    assert "Check firmware" in desk.board_setup.text()
    desk.board_setup.click()
    tool = desk.window.firmware_upload
    qtbot.addWidget(tool)
    assert tool.isModal()
    assert tool.device_combo.currentData() == "COM2"
    tool.firmware_checked.emit("COM1", True)
    assert "Check firmware" in desk.board_setup.text()
    tool.firmware_checked.emit("COM2", True)
    assert "Verified" in desk.board_setup.text()
    verified = desk.board_setup.palette().button().color()
    tool.firmware_checked.emit("COM2", False)
    assert "Check firmware" in desk.board_setup.text()
    assert desk.board_setup.palette().button().color() != verified
    tool.firmware_checked.emit("COM2", True)
    tool.reload_devices.click()
    assert "Check firmware" in desk.board_setup.text()
    tool.firmware_checked.emit("COM2", True)
    tool.close()
    f.device_combo.setCurrentIndex(0)
    f.device_combo.setCurrentIndex(1)
    assert "Check firmware" in desk.board_setup.text()


@pytest.mark.parametrize(
    "target, responding",
    [("Arduino Uno", True), ("Arduino Mega 2560", True), ("Arduino Uno", False)],
)
def test_successful_upload_verifies_the_active_port_automatically(
    desk, qtbot, arduino, target, responding
):
    desk.setup()
    editor = desk.window.firmware_upload
    qtbot.addWidget(editor)
    editor.board_combo.setCurrentText(target)
    arduino.legacy_firmware = not responding
    ready = responding and target == "Arduino Uno"
    with qtbot.waitSignal(editor.firmware_checked, timeout=2000) as signal:
        editor.upload_finished(True, "Firmware successfully uploaded!")
    assert signal.args == [desk.form.device_combo.currentData(), ready]
    assert ("Verified" in desk.board_setup.text()) == ready
    assert editor.check_button.isEnabled() and not arduino.is_open


def test_missing_session_port_requires_explicit_choice(desk, qtbot, monkeypatch):
    replacements = [SimpleNamespace(device=name, description="Uno") for name in ("COM9", "COM10")]
    monkeypatch.setattr(helpers, "list_serial_ports", lambda: replacements)
    desk.setup()
    editor = desk.window.firmware_upload
    qtbot.addWidget(editor)
    assert not editor.upload_button.isEnabled()
    assert not editor.check_button.isEnabled()
    editor.device_combo.setCurrentIndex(0)
    editor.device_combo.activated.emit(0)
    assert editor.check_button.isEnabled()
    editor.close()
    desk.form.device_combo.clear()
    assert "No port" in desk.board_setup.text()


def test_setup_selects_the_only_available_port(desk, qtbot, monkeypatch):
    monkeypatch.setattr(
        helpers, "list_serial_ports", lambda: [SimpleNamespace(device="COM9", description="Uno")]
    )
    desk.setup()
    editor = desk.window.firmware_upload
    qtbot.addWidget(editor)
    assert editor.device_combo.currentData() == "COM9"
    assert editor.upload_button.isEnabled() and editor.check_button.isEnabled()


def test_setup_action_respects_simulation_ni_and_running_session(desk, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    desk.execute(lambda: opened.append(desk.board_setup.isEnabled()))
    assert opened == [False]
    desk.family.setCurrentIndex(1)
    assert "NI-DAQmx" in desk.board_setup.text()
    desk.board_setup.click()
    assert "ni.com" in opened[-1]
    desk.buttons.button(4).click()
    desk.form.yes_simulate_radio.click()
    assert not desk.board_setup.isVisible()


def test_verified_port_fills_an_empty_session_only(desk, qtbot, monkeypatch):
    desk.form.device_combo.clear()
    ports = [SimpleNamespace(device=p, description="Uno") for p in ("COM1", "COM2")]
    monkeypatch.setattr(helpers, "list_serial_ports", lambda: ports)
    desk.setup()
    editor = desk.window.firmware_upload
    qtbot.addWidget(editor)
    editor.device_combo.setCurrentIndex(1)
    editor.device_combo.activated.emit(1)
    editor.firmware_checked.emit("COM2", True)
    assert desk.form.device_combo.currentData() == "COM2"
    assert "Verified" in desk.board_setup.text()
    editor.firmware_checked.emit("COM1", True)
    assert desk.form.device_combo.currentData() == "COM2"


def contrast(foreground, background):
    def luminance(brush):
        rgb = brush.color().getRgbF()[:3]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return sum(c * weight for c, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

    dark, light = sorted(map(luminance, (foreground, background)))
    return (light + 0.05) / (dark + 0.05)


def test_desktop_separates_canvas_inputs_and_summary(desk, qtbot):
    def repolish(widget):
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    qtbot.waitExposed(desk.window)
    repolish(desk.body)
    for board in (0, 1):
        desk.family.setCurrentIndex(board)
        for index in range(7):
            desk.buttons.button(index).click()
            form = desk.forms.currentWidget()
            for widget in (form, desk.summary, desk.board_setup):
                repolish(widget)
            qtbot.wait(0)
            palette = form.palette()
            assert palette.window().color().lightnessF() < 0.93
            assert contrast(palette.windowText(), palette.window()) >= 7
            assert desk.family.palette().base().color().lightnessF() > 0.97
            assert desk.summary.palette().window().color().lightnessF() < 0.88
            action = desk.board_setup.palette()
            assert contrast(action.buttonText(), action.button()) >= 4.5
    desk.family.setCurrentIndex(0)
    desk.setup()
    editor = desk.window.firmware_upload
    qtbot.addWidget(editor)
    for widget in (editor, editor.context, editor.board_combo):
        repolish(widget)
    qtbot.wait(0)
    assert editor.palette().window().color().lightnessF() < 0.93
    assert editor.context.palette().window().color().lightnessF() < 0.88
    assert editor.board_combo.palette().base().color().lightnessF() > 0.97


def test_help_opens_the_guide_of_the_current_route(desk, monkeypatch):
    import webbrowser

    from pydaq.guis.workbench import OPERATIONS

    guides = {
        "get": "data_acquisition",
        "send": "signal_generation",
        "step": "open_loop_experiment",
        "model": "system_identification",
        "pid": "pid_control",
        "lqr": "lqr_control",
        "ddc": "data_driven_control",
    }
    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    for board, suffix in enumerate(("arduino", "nidaq")):
        desk.family.setCurrentIndex(board)
        for index, op in enumerate(OPERATIONS):
            desk.buttons.button(index).click()
            desk.help_button.click()
            assert opened == [f"https://pydaq.org/{guides[op.key]}_{suffix}/"]
            opened.clear()


def test_every_serial_list_labels_ports_alike(qtbot, monkeypatch):
    from pydaq.guis import benchmarking_widget
    from pydaq.guis import data_driven_control_arduino_widget as ddc
    from pydaq.guis.benchmarking_widget import BenchmarkingWidget
    from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog

    ports = [
        SimpleNamespace(device="/dev/ttyACM0", description="ttyACM0"),
        SimpleNamespace(device="COM3", description="Arduino Uno (COM3)"),
        SimpleNamespace(device="COM4", description=""),
    ]
    for module in (helpers, benchmarking_widget, ddc):
        monkeypatch.setattr(module, "list_serial_ports", lambda: ports)
    expected = ["ttyACM0 (/dev/ttyACM0)", "Arduino Uno (COM3)", "COM4"]
    reference = QtWidgets.QComboBox()
    qtbot.addWidget(reference)
    helpers.update_com_ports_combo(reference)
    widgets = [
        BenchmarkingWidget(),
        ddc.Data_Driven_Control_Arduino_Widget(),
        Data_Driven_Control_Window_Dialog(),
    ]
    for widget in widgets:
        qtbot.addWidget(widget)
    combos = [
        reference,
        widgets[0].device_box,
        widgets[1].comboBox_arduino,
        widgets[2].combo_serial,
    ]
    for combo in combos:
        assert [combo.itemText(i) for i in range(combo.count())] == expected
        assert [combo.itemData(i) for i in range(combo.count())] == [p.device for p in ports]


def test_numbers_show_only_the_decimals_they_need(desk, qtbot):
    import re

    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    padded = re.compile(r"\.\d*0$")
    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    fields = dialog.findChildren(QtWidgets.QDoubleSpinBox)
    for board in range(2):
        desk.family.setCurrentIndex(board)
        for index in range(7):
            desk.buttons.button(index).click()
            fields += desk.forms.currentWidget().findChildren(QtWidgets.QDoubleSpinBox)
    for field in fields:
        assert not padded.search(field.cleanText()), (field.objectName(), field.text())
    period = desk.window.get_ino_placeholder.Ts_in
    for value, text in ((1, "1"), (0.02, "0.02"), (100, "100"), (0.125, "0.125")):
        period.setValue(value)
        assert period.cleanText() == text
    period.lineEdit().setText("0.25")
    period.interpretText()
    assert period.value() == 0.25 and period.cleanText() == "0.25"


def test_control_forms_use_the_experiment_vocabulary(desk):
    old = {
        "AI channels",
        "AO channels",
        "Sampling period (s)",
        "Terminal config.",
        "Terminal Config.",
        "Real Time",
        "num_M",
        "den_M",
        "Simulation?",
        "State Error (e)",
        "Control Effort (u)",
    }
    for board in range(2):
        desk.family.setCurrentIndex(board)
        for index in range(4):
            desk.buttons.button(index).click()
            plots = (
                desk.form.yes_rt_plot_radio,
                desk.form.yes_ate_plot_radio,
                desk.form.no_plot_radio,
            )
            assert [b.text() for b in plots] == ["Real time", "At the end", "Off"]
        for index in (4, 5, 6):
            desk.buttons.button(index).click()
            f = desk.form
            widgets = f.findChildren(QtWidgets.QLabel) + f.findChildren(QtWidgets.QAbstractButton)
            texts = [
                w.text().strip()
                for w in widgets
                if w.isVisible() and w.text().strip() and not w.text().startswith("<")
            ]
            assert not [t for t in texts if t.endswith((":", "?")) or t in old], (
                board,
                desk.op.key,
                texts,
            )
            assert {"Input channels", "Output channels", "Mode"} <= set(texts), (board, desk.op.key)
            assert f.label_simulate.text() == "Mode"
            assert (f.no_simulate_radio.text(), f.yes_simulate_radio.text()) == (
                "Hardware",
                "Simulation",
            )
            assert f.no_simulate_radio.x() < f.yes_simulate_radio.x()
            assert f.no_simulate_radio.property("segment") and f.yes_simulate_radio.property(
                "segment"
            )
            if desk.op.key == "lqr":
                plots = (f.yes_rt_plot_radio, f.yes_ate_plot_radio, f.no_plot_radio)
                assert [b.text() for b in plots] == ["Real time", "At the end", "Off"]
                assert all(b.property("segment") for b in plots)
                assert f.label_warning.parentWidget() is f.label_simulate.parentWidget()


def test_high_rate_acquisition_requires_explicit_performance_selection(desk):
    form = desk.form
    form.Ts_in.setValue(0.000018)
    assert form.adc_profile.currentData() == "precision"
    assert "precision" in desk.status.text().lower() and not desk.actions.isEnabled()
    form.adc_profile.setCurrentIndex(1)
    assert desk.actions.isEnabled() and "resolution" in desk.summary.text()
    desk.family.setCurrentIndex(1)
    assert not hasattr(desk.form, "adc_profile")


@pytest.mark.parametrize("index", [0, 2, 3])
def test_arduino_experiments_offer_the_same_adc_choices(desk, index):
    desk.buttons.button(index).click()
    selector = desk.form.adc_profile
    assert [selector.itemText(i) for i in range(selector.count())] == [
        "Maximum precision",
        "Maximum performance",
    ]
    assert selector.currentData() == "precision"
    selector.setCurrentIndex(1)
    assert "may reduce effective resolution" in desk.summary.text()
    desk.family.setCurrentIndex(1)
    assert not hasattr(desk.form, "adc_profile")


@pytest.mark.parametrize("board", [0, 1])
def test_save_data_defaults_to_yes_on_every_recording_form(desk, board):
    desk.family.setCurrentIndex(board)
    for index in (0, 2, 3, 4, 5, 6):
        desk.buttons.button(index).click()
        assert desk.form.yes_save_radio.isChecked(), desk.op.title
        assert "Save to" in desk.summary.text(), desk.op.title


@pytest.mark.parametrize("board", [0, 1])
def test_ddc_cycle_saves_by_default_and_respects_no(desk, board, monkeypatch, qtbot):
    from pydaq.guis.data_driven_control_nidaq_window_dialog import (
        Data_Driven_Control_NIDAQ_Window_Dialog,
    )
    from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog

    dialog_type = (Data_Driven_Control_Window_Dialog, Data_Driven_Control_NIDAQ_Window_Dialog)[
        board
    ]
    direct = dialog_type()
    qtbot.addWidget(direct)
    assert direct.check_save.isChecked() and direct.edit_path.text()
    direct.close()

    opened = []
    monkeypatch.setattr(dialog_type, "exec", lambda self: opened.append(self))
    desk.family.setCurrentIndex(board)
    desk.buttons.button(6).click()
    desk.form.yes_simulate_radio.click()
    desk.form.no_save_radio.click()
    desk.form.show_graph_window()
    assert len(opened) == 1 and not opened[0].check_save.isChecked()
    opened[0].close()


@pytest.mark.parametrize("board", [0, 1], ids=["arduino", "ni-daq"])
@pytest.mark.parametrize("simulation", [False, True], ids=["hardware", "simulation"])
def test_ddc_session_opens_with_the_parameters_shown_in_the_workbench(
    desk, board, simulation, monkeypatch, tmp_path
):
    from pydaq.guis.data_driven_control_nidaq_window_dialog import (
        Data_Driven_Control_NIDAQ_Window_Dialog,
    )
    from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog

    dialog_type = (Data_Driven_Control_Window_Dialog, Data_Driven_Control_NIDAQ_Window_Dialog)[
        board
    ]
    opened = []
    monkeypatch.setattr(dialog_type, "exec", lambda self: opened.append(self))
    desk.family.setCurrentIndex(board)
    desk.buttons.button(6).click()
    form = desk.form
    if simulation:
        form.yes_simulate_radio.click()
    elif not board:
        desk._firmware_checks[form.device_combo.currentData()] = True
        desk.sync()
    form.doubleSpinBox_setpoint.setValue(2.75)
    form.doubleSpinBox_period.setValue(0.02)
    form.spinBox_l.setValue(17)
    form.path_line_edit.setText(str(tmp_path))

    assert desk.actions.isEnabled()
    desk.actions.currentWidget().click()
    (dialog,) = opened
    assert dialog.spin_setpoint.value() == 2.75
    assert dialog.spin_ts.value() == 0.02
    assert dialog.spin_l.value() == 17
    assert dialog.edit_beta.beta() == form.plainTextEdit_beta.beta()
    assert dialog.edit_num_M.values() == form.lineEdit_num_M.values()
    assert dialog.edit_den_M.values() == form.lineEdit_den_M.values()
    assert dialog.edit_path.text() == str(tmp_path) and dialog.check_save.isChecked()
    assert dialog.group_arduino.isHidden() and dialog.group_ncbt.isHidden()
    dialog.cycle_settings_button.click()
    settings = dialog.cycle_settings.toPlainText()
    assert dialog.cycle_settings.isReadOnly()
    assert "Instrument length: 17" in settings
    assert form.lineEdit_num_M.text() in settings
    assert form.lineEdit_den_M.text() in settings
    assert form.plainTextEdit_beta.toPlainText() in settings
    if not simulation:
        assert form.device_combo.currentText() in dialog.cycle_target.text()
        assert form.ai_channel_combo.currentText() in dialog.cycle_target.text()
        assert form.ao_channel_combo.currentText() in dialog.cycle_target.text()
        if board:
            assert form.terminal_config_combo.currentText() in dialog.cycle_target.text()
    if board:
        assert dialog.cfg0["simulate"] is simulation
        assert dialog.cfg0["device"] == form.device_combo.currentData()
        assert dialog.cfg0["terminal"] == form.terminal_config_combo.currentText()
    else:
        assert dialog._incoming["simulate"] is simulation
    dialog.close()


@pytest.mark.parametrize("board", [0, 1], ids=["arduino", "ni-daq"])
def test_ddc_splits_session_and_editors_without_hiding_the_main_action(desk, qtbot, board):
    from PySide6.QtCore import QRect, Qt

    desk.window.resize(1366, 768)
    desk.family.setCurrentIndex(board)
    desk.buttons.button(6).click()
    form = desk.form
    form.yes_simulate_radio.click()
    page = desk.forms.currentWidget()
    plant = form.findChild(QtWidgets.QToolButton, "ddcPlantToggle")
    design = form.findChild(QtWidgets.QToolButton, "ddcDesignToggle")
    files = form.findChild(QtWidgets.QToolButton, "ddcFilesToggle")
    assert all(button is not None for button in (plant, design, files))
    assert all(button.isVisible() and not button.isChecked() for button in (plant, design, files))
    assert "0.2" in form.findChild(QtWidgets.QLabel, "ddcPlantModel").text()
    assert "0.25" in form.findChild(QtWidgets.QLabel, "ddcDesignModel").text()
    assert not form.lineEdit_numerator.isVisible() and not form.plainTextEdit_beta.isVisible()
    assert not form.lineEdit_u_data_path.isVisible()

    def assert_primary_fields_fit():
        viewport = page.viewport()
        for field in (
            form.yes_simulate_radio,
            form.doubleSpinBox_period,
            form.doubleSpinBox_setpoint,
            form.yes_save_radio,
            form.path_line_edit,
            form.path_folder_browse,
        ):
            bounds = QRect(field.mapTo(viewport, field.rect().topLeft()), field.size())
            assert viewport.rect().contains(bounds), field.objectName()
        assert page.horizontalScrollBar().maximum() == 0

    qtbot.waitUntil(assert_primary_fields_fit, timeout=15000)
    assert desk.actions.currentWidget().text() == "Open simulation"

    plant.setFocus()
    qtbot.keyClick(plant, Qt.Key_Space)
    assert form.lineEdit_numerator.isVisible()
    qtbot.keyClick(plant, Qt.Key_Tab)
    assert form.lineEdit_numerator.size_spin.hasFocus()
    form.lineEdit_numerator.table.item(0, 1).setText(".23")
    plant.click()
    assert "0.23" in form.findChild(QtWidgets.QLabel, "ddcPlantModel").text()
    assert not form.lineEdit_numerator.isVisible()

    design.click()
    files.click()
    assert all(
        field.isVisible()
        for field in (
            form.lineEdit_num_M,
            form.plainTextEdit_beta,
            form.spinBox_l,
            form.lineEdit_u_data_path,
            form.lineEdit_y_data_path,
            form.lineEdit_r_data_path,
            form.lineEdit_t_data_path,
            form.pushButton_confirm,
            form.plainTextEdit_rho,
        )
    )
    # Enter compact mode first. Qt's minimum window width depends on the platform.
    desk.window.resize(desk.window.width(), 540)
    qtbot.waitUntil(desk.session.isHidden, timeout=15000)
    desk.body.layout().activate()
    desk.window.layout().activate()
    desk.window.resize(800, 540)

    def assert_compact_layout():
        assert desk.window.width() == max(800, desk.window.minimumWidth())
        assert desk.session.isHidden() and desk.summary.isHidden()
        assert page.widget().width() == page.viewport().width()
        assert page.horizontalScrollBar().maximum() == 0

    qtbot.waitUntil(assert_compact_layout, timeout=15000)
    assert desk.actions.currentWidget().isVisible()
    form.no_simulate_radio.click()
    assert (
        not plant.isVisible()
        and form.ai_channel_combo.isVisible()
        and form.ao_channel_combo.isVisible()
    )
    form.yes_simulate_radio.click()
    assert form.lineEdit_numerator.values() == [0, 0.23]


def test_ddc_links_validation_to_the_collapsed_editor(desk):
    desk.buttons.button(6).click()
    form = desk.form
    form.yes_simulate_radio.click()
    field = form.lineEdit_den_M.table.item(0, 0)
    field.setText("invalid")
    toggle = form.findChild(QtWidgets.QToolButton, "ddcDesignToggle")
    feedback = form.findChild(QtWidgets.QLabel, "ddcCoefficientIssue")
    assert not desk.actions.isEnabled() and not toggle.isChecked()
    assert feedback.isVisible() and "Controller design" in feedback.text()
    feedback.linkActivated.emit("coefficients")
    assert toggle.isChecked() and form.lineEdit_den_M.isVisible()
    field.setText("1")
    assert desk.actions.isEnabled() and not feedback.isVisible()


def test_ni_signal_generation_summary_reports_hardware_timing_with_fallback(desk):
    desk.family.setCurrentIndex(1)
    desk.buttons.button(1).click()
    text = desk.summary.text()
    assert "Hardware-timed AO (software fallback if unsupported)" in text
    assert "Software timing" not in text


@pytest.mark.parametrize(
    "cells, reason",
    [
        ({"R": [(1, 1, "-1")]}, "R must be positive definite"),
        ({"R": [(1, 1, "0")]}, "R must be positive definite"),
        ({"Q": [(0, 1, "1")]}, "Q must be symmetric"),
        ({"Q": [(0, 0, "-1")]}, "Q must be positive semidefinite"),
        (
            {"A": [(0, 0, "2"), (0, 1, "0"), (1, 0, "0")], "B": [(0, 0, "0"), (0, 1, "0")]},
            "No LQR solution",
        ),
    ],
)
def test_matrix_editor_blocks_apply_when_lqr_has_no_valid_solution(qtbot, cells, reason):
    from pydaq.guis.lqr_matrices_widget import Select_LQR_Matrices_Widget

    editor = Select_LQR_Matrices_Widget()
    qtbot.addWidget(editor)
    assert editor.select_button.isEnabled()
    for key, entries in cells.items():
        for row, col, text in entries:
            getattr(editor, "table" + key).item(row, col).setText(text)
    assert reason in editor.context.text()
    assert not editor.select_button.isEnabled()
    with qtbot.assertNotEmitted(editor.dataEntered):
        editor.select_button.click()


def test_matrix_editor_releases_apply_once_matrices_are_repaired(qtbot):
    from pydaq.guis.lqr_matrices_widget import Select_LQR_Matrices_Widget

    editor = Select_LQR_Matrices_Widget()
    qtbot.addWidget(editor)
    editor.tableR.item(1, 1).setText("-1")
    assert not editor.select_button.isEnabled()
    editor.tableR.item(1, 1).setText("1")
    assert editor.select_button.isEnabled()
    assert "DIMENSIONS" in editor.context.text()


def open_signal_generation(desk, board, path):
    desk.family.setCurrentIndex(board)
    desk.buttons.button(1).click()
    f = desk.form
    f.Ts_in.setValue(0.1)
    f.path_line_edit.setText(str(path))
    return f


@pytest.mark.parametrize("board", [0, 1])
@pytest.mark.parametrize(
    "content, reason",
    [
        (None, "Signal file not found."),
        ("1 a\n", "Signal file cannot be read"),
        ("", "Signal file is empty."),
        ("1 2\n3 4\n", "The signal file has 2 columns but 1 output channel is selected."),
    ],
)
def test_invalid_signal_file_blocks_generation_with_the_reason(
    desk, tmp_path, board, content, reason
):
    path = tmp_path / "signal.dat"
    if content is not None:
        path.write_text(content)
    open_signal_generation(desk, board, path)
    assert reason in desk.status.text()
    assert not desk.actions.isEnabled()


@pytest.mark.parametrize("board", [0, 1])
def test_signal_file_with_one_column_per_selected_output_is_accepted(desk, tmp_path, board):
    path = tmp_path / "signal.dat"
    path.write_text("0 1\n2 3\n4 5\n")
    f = open_signal_generation(desk, board, path)
    f.channel_actions[1].setChecked(True)
    assert desk.actions.isEnabled()
    assert "3 samples × 2 columns" in desk.summary.text()


@pytest.mark.parametrize(
    "generated, heading, error, save",
    [
        (0, "Generation failed", "Device disconnected", True),
        (0, "Generation failed", "Waveform rejected", True),
        (2, "Generation incomplete", "generation stopped before the final sample", True),
        (3, "Session complete", None, True),
        (3, "Session complete", None, False),
    ],
)
def test_ni_generation_reports_the_confirmed_sample_count(
    desk,
    tmp_path,
    clock,
    nidaq,
    monkeypatch,
    generated,
    heading,
    error,
    save,
):
    from fakes import FakeTask

    path = tmp_path / "signal.dat"
    path.write_text("0 1\n2 3\n4 5\n")
    form = open_signal_generation(desk, 1, path)
    form.channel_actions[1].setChecked(True)
    form.no_plot_radio.click()
    assert form.save_timestamps.isChecked()
    form.save_timestamps.setChecked(save)

    if error == "Device disconnected":

        def fail_to_open(task, *args):
            raise OSError(error)

        monkeypatch.setattr(FakeTask, "__init__", fail_to_open)
    elif generated == 0:
        write = FakeTask.write

        def reject_buffer(task, values, **kwargs):
            if task.timing.configured:
                raise TypeError(error)
            return write(task, values, **kwargs)

        monkeypatch.setattr(FakeTask, "write", reject_buffer)
    else:
        monkeypatch.setattr(FakeTask, "total_samp_per_chan_generated", generated)

    button = desk.actions.currentWidget()
    assert button.isEnabled()
    if error:
        with pytest.warns(UserWarning, match=error):
            button.click()
    else:
        button.click()

    assert desk.status.text().startswith(heading)
    assert desk.notice.isVisible() and desk.notice.windowTitle() == heading
    assert f"{generated}/3 samples per channel" in desk.notice.text()
    if error:
        assert error in desk.notice.text()
    assert desk.window.fetched_object.sent_data_history == {
        "ao0": [0.0, 2.0, 4.0][:generated],
        "ao1": [1.0, 3.0, 5.0][:generated],
    }
    times = desk.window.fetched_object.saved_time_file
    if save and generated > 0:
        assert times is not None and times.is_file()
        assert times.parent.parent == tmp_path and times.parent.name.startswith(
            "signal_generation_"
        )
        assert (times.parent / "timing.json").is_file()
        assert str(times) in desk.notice.text()
    else:
        assert times is None
        assert "Saved to" not in desk.notice.text()
    assert not any(nidaq.ao_now.values()) and nidaq.closed == len(nidaq.tasks)


@pytest.mark.parametrize(
    ("sent", "reason", "heading"),
    [
        (0, "Arduino disconnected", "Generation failed"),
        (5000, "Arduino deadline missed", "Generation incomplete"),
        (49889, "Missing Arduino confirmation", "Generation incomplete"),
        (49889, None, "Session complete"),
    ],
)
def test_arduino_generation_reports_the_actual_outcome(
    desk,
    tmp_path,
    clock,
    arduino,
    monkeypatch,
    sent,
    reason,
    heading,
):
    from pydaq.utils import arduino_schedule

    path = tmp_path / "signal.dat"
    path.write_text("0\n5\n" * 24944 + "0\n")
    form = open_signal_generation(desk, 0, path)
    form.Ts_in.setValue(0.001)
    form.no_plot_radio.click()
    (channel,) = form.get_selected_channels()
    monkeypatch.setattr(arduino_schedule, "supported", lambda *_: True)

    def generate(port, channels, data, ts, buffer, stopped):
        assert ts == 0.001 and len(data) == 49889
        for index in range(sent):
            buffer.append_sample(index * ts, {channel: data[index, 0]})
        if reason:
            raise RuntimeError(reason)
        return True

    monkeypatch.setattr(arduino_schedule, "generate", generate)
    button = desk.actions.currentWidget()
    assert button.isEnabled()
    if reason:
        with pytest.warns(UserWarning, match=reason):
            button.click()
    else:
        button.click()

    assert desk.notice.windowTitle() == heading
    assert desk.status.text().startswith(heading)
    assert f"{sent}/49889 samples per channel" in desk.notice.text()
    if reason:
        assert reason in desk.notice.text()
    assert len(desk.window.fetched_object.sent_data_history[channel]) == sent


@pytest.mark.parametrize("board", [0, 1])
def test_summary_describes_the_signal_file(desk, tmp_path, board):
    path = tmp_path / "signal.dat"
    path.write_text("\n".join(["0", "1.5", "5", "2", "0"]))
    open_signal_generation(desk, board, path)
    text = desk.summary.text()
    assert desk.actions.isEnabled()
    assert "5 samples × 1 column" in text
    assert "0.5 s" in text
    assert "0 to 5 V" in text


def test_ni_signal_outside_the_output_range_is_blocked(desk, tmp_path):
    path = tmp_path / "signal.dat"
    path.write_text("0\n6\n")
    f = open_signal_generation(desk, 1, path)
    f.out_range_max_in.setValue(5)
    assert "outside the output range" in desk.status.text()
    assert not desk.actions.isEnabled()
    f.out_range_max_in.setValue(10)
    assert desk.actions.isEnabled()


@pytest.mark.parametrize("board", [0, 1])
def test_signal_preview_draws_the_file_and_explains_problems(desk, tmp_path, board):
    path = tmp_path / "signal.dat"
    f = open_signal_generation(desk, board, path)
    preview = desk.forms.currentWidget().findChild(QtWidgets.QLabel, "signalPreview")
    assert preview is not None and preview.pixmap().isNull()
    assert "not found" in preview.text()
    assert not desk.actions.isEnabled()
    path.write_text("0\n5\n0\n5\n")
    f.Ts_in.setValue(0.2)
    assert f.path_line_edit.text() == str(path)
    assert desk.actions.isEnabled()
    assert "4 samples × 1 column" in desk.summary.text()
    assert not preview.pixmap().isNull()
    assert "4 samples" in preview.accessibleName()
    image = preview.pixmap().toImage()
    ratio = image.devicePixelRatio()
    for x, y in ((40, 72), (87, 54), (120, 36), (200, 72), (270, 36)):
        assert image.pixelColor(round(x * ratio), round(y * ratio)).name() == "#005452"


def test_arduino_signal_preview_reflects_pwm_and_digital_modes(desk, tmp_path):
    path = tmp_path / "pwm_signal.dat"
    path.write_text("0.47\n2.50\n4.20\n0.10\n")
    f = open_signal_generation(desk, 0, path)  # 0 = Arduino
    f.Ts_in.setValue(0.1)
    preview = desk.forms.currentWidget().findChild(QtWidgets.QLabel, "signalPreview")
    assert "PWM (0–255)" in preview.accessibleName()
    assert desk.actions.isEnabled()

    # Pure 0/5 V signal reports digital 0/5 V mode.
    path.write_text("0\n5\n0\n5\n")
    f.Ts_in.setValue(0.2)
    assert "digital 0/5 V" in preview.accessibleName()

    # Out-of-range voltage on Arduino disables Start and reports the issue.
    path.write_text("-0.5\n2.5\n6.0\n")
    f.Ts_in.setValue(0.3)
    assert "0–5 V" in desk.status.text()
    assert not desk.actions.isEnabled()

    # On NI-DAQ (1), analog values are preserved without PWM tag.
    path.write_text("0.47\n2.50\n4.20\n0.10\n")
    open_signal_generation(desk, 1, path)
    preview_ni = desk.forms.currentWidget().findChild(QtWidgets.QLabel, "signalPreview")
    assert "PWM" not in preview_ni.accessibleName()


def test_compact_layout_keeps_hardware_setup_in_the_header(desk, qtbot):
    desk.window.resize(1000, 600)
    qtbot.waitUntil(desk.session.isHidden, timeout=15000)
    qtbot.waitUntil(desk.board_setup.isVisible)
    assert desk.board_setup.parentWidget() is desk.help_button.parentWidget()
    assert "Hardware Setup" in desk.board_setup.text()
    desk.board_setup.click()
    tool = desk.window.firmware_upload
    qtbot.addWidget(tool)
    assert tool.isVisible()
    tool.close()
    desk.window.resize(1400, 900)
    qtbot.waitUntil(desk.session.isVisible)
    qtbot.waitUntil(desk.board_setup.isVisible)
    assert desk.session.isAncestorOf(desk.board_setup)


@pytest.mark.parametrize("board", [0, 1])
@pytest.mark.parametrize("moment", [10, 12])
def test_step_at_or_after_the_end_of_the_session_is_blocked(desk, board, moment):
    desk.family.setCurrentIndex(board)
    desk.buttons.button(2).click()
    f = desk.form
    f.sesh_dur_in.setValue(10)
    f.step_on_s_in.setValue(moment)
    assert "Step time must be shorter than the session duration." in desk.status.text()
    assert not desk.actions.isEnabled()
    f.step_on_s_in.setValue(3)
    assert desk.actions.isEnabled()


def test_step_with_equal_initial_and_final_voltage_is_blocked(desk):
    desk.family.setCurrentIndex(1)
    desk.buttons.button(2).click()
    f = desk.form
    f.step_range_min_in.setValue(2)
    f.step_range_max_in.setValue(2)
    assert "Initial and final voltages are equal" in desk.status.text()
    assert not desk.actions.isEnabled()
    f.step_range_max_in.setValue(4)
    assert desk.actions.isEnabled()


@pytest.mark.parametrize("name", ["stepPreview", "signalPreview"])
def test_previews_are_drawn_at_the_screen_pixel_ratio(desk, tmp_path, monkeypatch, name):
    monkeypatch.setattr(QtWidgets.QLabel, "devicePixelRatioF", lambda self: 2.0)
    drawn = {}
    set_pixmap = QtWidgets.QLabel.setPixmap
    # The label rescales to its own screen, which is 1:1 offscreen, so keep what the preview hands it.
    monkeypatch.setattr(
        QtWidgets.QLabel,
        "setPixmap",
        lambda self, pixmap: (
            drawn.__setitem__(self.objectName(), pixmap),
            set_pixmap(self, pixmap),
        ),
    )
    path = tmp_path / "signal.dat"
    path.write_text("0\n5\n")
    desk.family.setCurrentIndex(1)
    desk.buttons.button(2 if name == "stepPreview" else 1).click()
    f = desk.form
    if name == "stepPreview":
        f.step_on_s_in.setValue(4)
    else:
        f.path_line_edit.setText(str(path))
    pixmap = drawn[name]
    assert pixmap.devicePixelRatio() == 2.0
    assert (pixmap.width(), pixmap.height()) == (640, 180)


ARDUINO_INPUTS = [f"A{i}" for i in range(16)]
ARDUINO_OUTPUTS = [f"D{i}" for i in range(2, 54)]
ARDUINO_PWM = [f"D{i}" for i in (*range(2, 14), 44, 45, 46)]


@pytest.mark.parametrize(
    "index,inputs,outputs",
    [
        (0, ARDUINO_INPUTS, None),
        (1, None, ARDUINO_PWM),
        (2, ARDUINO_INPUTS, ARDUINO_OUTPUTS),
        (3, ARDUINO_INPUTS, ARDUINO_PWM),
        (4, ARDUINO_INPUTS, ARDUINO_PWM),
        (5, ARDUINO_INPUTS, ARDUINO_PWM),
        (6, ARDUINO_INPUTS, ARDUINO_PWM),
    ],
)
def test_arduino_forms_offer_the_pins_of_every_supported_board(desk, index, inputs, outputs):
    from pydaq.guis.workbench import OPERATIONS

    f = getattr(desk.window, OPERATIONS[index].forms[0])
    offered = getattr(f, "available_channels", None)
    if inputs:
        assert getattr(f, "available_ai_channels", offered) == inputs
    if outputs:
        assert getattr(f, "available_ao_channels", offered) == outputs


@pytest.mark.parametrize("index,last_pin", [(1, "D46"), (2, "D53"), (5, "D46")])
def test_arduino_multi_outputs_use_one_scrollable_menu(desk, qtbot, index, last_pin):
    from PySide6.QtCore import QPoint, Qt

    desk.buttons.button(index).click()
    form = desk.form
    if index == 1:
        menu, combo, selected = form.channel_menu, form.channel_combo, form.get_selected_channels
    else:
        menu, combo, selected = form.ao_menu, form.ao_channel_combo, form.get_selected_ao
    menu.popup(combo.mapToGlobal(combo.rect().bottomLeft()))
    try:
        scroll = menu.findChild(QtWidgets.QScrollArea)
        assert scroll is not None
        assert scroll.verticalScrollBar().maximum() > 0
        for pin in ("D9", last_pin):
            box = next(
                widget
                for widget in scroll.findChildren(QtWidgets.QCheckBox)
                if widget.text() == pin
            )
            scroll.ensureWidgetVisible(box)
            qtbot.mouseClick(box, Qt.LeftButton, pos=QPoint(7, box.height() // 2))
            assert pin in selected()
            assert menu.isVisible()
        assert f"D9, {last_pin}" in desk.summary.text()
    finally:
        menu.hide()


@pytest.mark.parametrize("index,last_pin", [(3, "D46"), (4, "D46"), (6, "D46")])
def test_arduino_single_output_list_scrolls_and_accepts_keyboard_selection(
    desk, qtbot, index, last_pin
):
    from PySide6.QtCore import Qt

    desk.buttons.button(index).click()
    combo = desk.form.ao_channel_combo
    assert combo.maxVisibleItems() == 8
    qtbot.waitUntil(combo.isVisible)
    qtbot.waitUntil(lambda: combo.count() > combo.maxVisibleItems())
    qtbot.waitUntil(lambda: combo.itemText(combo.count() - 1) == last_pin)
    combo.showPopup()
    try:
        view = combo.view()

        # Wait for the native popup and its scroll range before sending keys.
        def popup_ready():
            handle = view.window().windowHandle()
            return view.isVisible() and handle is not None and handle.isExposed()

        qtbot.waitUntil(popup_ready, timeout=15000)
        view.doItemsLayout()
        bar = view.verticalScrollBar()
        qtbot.waitUntil(lambda: bar.maximum() > bar.minimum(), timeout=15000)
        qtbot.keyClick(view, Qt.Key_Home)
        qtbot.waitUntil(
            lambda: view.currentIndex().row() == 0 and bar.value() == bar.minimum(),
            timeout=15000,
        )
        qtbot.keyClick(view, Qt.Key_End)
        qtbot.waitUntil(
            lambda: bar.value() > bar.minimum() and view.currentIndex().data() == last_pin,
            timeout=15000,
        )
        assert view.viewport().rect().intersects(view.visualRect(view.currentIndex()))
        qtbot.keyClick(view, Qt.Key_Return)
        assert combo.currentText() == last_pin
        assert last_pin in desk.summary.text()
    finally:
        combo.hidePopup()


def test_arduino_step_allows_selecting_every_mega_output(desk):
    desk.buttons.button(2).click()
    form = desk.form
    for action in form.ao_actions:
        action.setChecked(True)
    assert form.get_selected_ao() == ARDUINO_OUTPUTS
    assert desk.actions.isEnabled(), desk.status.text()


@pytest.mark.parametrize(
    ("ts", "cutoff", "heading", "received", "expected", "elapsed", "reason"),
    [
        (0.01, None, "Session complete", 1001, 1001, "10", None),
        (
            0.01,
            60,
            "Session incomplete",
            60,
            1001,
            "0.59",
            "Timeout waiting for binary data frames",
        ),
        (0.01, 0, "Session failed", 0, 1001, "0", "Timeout waiting for binary data frames"),
        (0.001, None, "Configuration rejected", 0, 10001, "0", "use ts >= 0.00109 s"),
    ],
)
def test_arduino_step_reports_duration_and_actual_outcome(
    desk,
    arduino,
    clock,
    monkeypatch,
    ts,
    cutoff,
    heading,
    received,
    expected,
    elapsed,
    reason,
):
    arduino.board = "MEGA2560,16,70"
    desk.buttons.button(2).click()
    form = desk.form
    form.Ts_in.setValue(ts)
    form.sesh_dur_in.setValue(10)
    form.step_on_s_in.setValue(3)
    form.no_save_radio.click()
    form.no_plot_radio.click()
    for action in form.ao_actions:
        if action.text() in {"D9", "D12"}:
            action.setChecked(True)
    form.ao_actions[0].setChecked(False)
    assert form.get_selected_ao() == ["D9", "D12"]

    if cutoff is not None:
        read = arduino.read

        def stop_responding(size):
            if arduino._stream_mask and arduino._seq >= cutoff:
                return b""
            return read(size)

        monkeypatch.setattr(arduino, "read", stop_responding)

    button = desk.actions.currentWidget()
    assert button.isEnabled()
    if reason:
        with pytest.warns(UserWarning, match=reason):
            button.click()
    else:
        button.click()

    assert desk.notice.windowTitle() == heading
    assert desk.status.text().startswith(heading)
    assert f"{received}/{expected} samples per channel" in desk.notice.text()
    assert f"{elapsed} s measured / 10 s requested" in desk.notice.text()
    assert len(desk.window.fetched_object.time_var["A0"]) == received
    if reason:
        assert reason in desk.notice.text()
    if heading == "Configuration rejected":
        assert not any(command.startswith("S:") for command in arduino.sent)


@pytest.mark.parametrize("outcome", ["saved", "rejected", "write_error"])
def test_arduino_step_reports_actual_save_outcome(
    desk, arduino, clock, tmp_path, monkeypatch, outcome
):
    from pathlib import Path

    from pydaq.open_loop_experiment import OpenLoopExperiment

    arduino.board = "MEGA2560,16,70"
    desk.buttons.button(2).click()
    form = desk.form
    form.Ts_in.setValue(0.001 if outcome == "rejected" else 0.01)
    form.sesh_dur_in.setValue(10)
    form.step_on_s_in.setValue(3)
    form.yes_save_radio.click()
    form.no_plot_radio.click()
    target = tmp_path / "recording"
    target.mkdir()
    form.path_line_edit.setText(str(target))
    if outcome == "rejected":
        (target / "time.dat").write_text("previous recording")
    elif outcome == "write_error":
        original_save = OpenLoopExperiment._save_data

        def fail_output(self, data, name, **kwargs):
            if name == "output.dat":
                raise OSError("cannot write output.dat")
            return original_save(self, data, name, **kwargs)

        monkeypatch.setattr(OpenLoopExperiment, "_save_data", fail_output)

    button = desk.actions.currentWidget()
    if outcome == "rejected":
        with pytest.warns(UserWarning, match="too short"):
            button.click()
    elif outcome == "write_error":
        with pytest.warns(UserWarning, match="Could not save Arduino Open-Loop Experiment"):
            button.click()
    else:
        button.click()

    notice = desk.notice.text()
    if outcome == "saved":
        saved_dir = Path(desk.window.fetched_object.path)
        assert saved_dir.parent == target and saved_dir.name.startswith("step_response_")
        assert f"Saved to {saved_dir}" in notice
        assert {item.name for item in saved_dir.iterdir()} == {
            "timing.json",
            "time.dat",
            "input.dat",
            "output.dat",
        }
    elif outcome == "rejected":
        assert "No data saved" in notice and "Saved to" not in notice
        assert sorted(item.name for item in target.iterdir()) == ["time.dat"]
        assert (target / "time.dat").read_text() == "previous recording"
    else:
        assert "Save incomplete" in notice and "output.dat" in notice and "Saved to" not in notice
        assert desk.notice.windowTitle() == "Session complete"
        assert desk.window.fetched_object.time_var["A0"][-1] == pytest.approx(10.0)


def test_arduino_reads_at_most_six_inputs_at_once(desk):
    f = desk.form
    for action in f.channel_actions[:7]:
        action.setChecked(True)
    assert "Arduino reads at most 6 analog inputs at once." in desk.status.text()
    assert not desk.actions.isEnabled()
    f.channel_actions[6].setChecked(False)
    assert desk.actions.isEnabled()


def test_matrix_editor_shows_the_gain_and_closed_loop_poles_live(qtbot):
    import numpy as np
    from scipy.linalg import solve_discrete_are

    from pydaq.guis.lqr_matrices_widget import Select_LQR_Matrices_Widget

    editor = Select_LQR_Matrices_Widget()
    qtbot.addWidget(editor)
    A, B = editor.default_matrices["A"], editor.default_matrices["B"]

    def expected(Q):
        P = solve_discrete_are(A, B, Q, np.eye(2))
        K = np.linalg.solve(B.T @ P @ B + np.eye(2), B.T @ P @ A)
        return K, np.linalg.eigvals(A - B @ K)

    K, poles = expected(np.eye(2))
    text = editor.context.text()
    assert "GAIN K" in text and "CLOSED-LOOP POLES" in text and "Stable" in text
    assert all(f"{k:.4g}" in text for k in K.ravel())
    assert all(f"{abs(p):.4g}" in text for p in poles)
    editor.tableQ.item(0, 0).setText("50")
    K, _ = expected(np.diag([50.0, 1.0]))
    assert f"{K[0, 0]:.4g}" in editor.context.text()
    editor.tableR.item(1, 1).setText("-1")
    assert "GAIN K" not in editor.context.text()


def define_lqr(desk, qtbot, board, simulate=False):
    desk.family.setCurrentIndex(board)
    desk.buttons.button(5).click()
    f = desk.form
    if simulate:
        f.yes_simulate_radio.click()
    f.insert_matrices.click()
    qtbot.waitUntil(f.Matrices.isVisible)
    f.Matrices.select_button.click()  # default system: 2 states, 2 inputs
    return f


@pytest.mark.parametrize("board", [0, 1])
def test_lqr_channels_must_match_the_matrices(desk, qtbot, monkeypatch, board):
    monkeypatch.setattr(
        helpers, "list_serial_ports", lambda: [SimpleNamespace(device="COM1", description="Uno")]
    )
    f = define_lqr(desk, qtbot, board)
    f.reload_devices.click()
    assert "select 2 analog inputs and 2 outputs" in desk.status.text()
    assert not desk.actions.isEnabled()
    for actions in (f.ai_actions, f.ao_actions):
        next(a for a in actions if not a.isChecked()).setChecked(True)
    assert desk.actions.isEnabled()


def test_lqr_simulation_ignores_the_channels(desk, qtbot):
    define_lqr(desk, qtbot, 0, simulate=True)
    assert desk.actions.isEnabled()


@pytest.mark.parametrize("board", [0, 1])
def test_lqr_reference_can_be_edited_again(desk, qtbot, board):
    f = define_lqr(desk, qtbot, board, simulate=True)
    button = desk.forms.currentWidget().findChild(QtWidgets.QPushButton, "editReference")
    assert button.text() == "Edit reference…" and not button.isEnabled()
    f.yes_reference_radio.click()
    qtbot.waitUntil(f.RefWindow.isVisible)
    f.RefWindow.close()
    first = f.RefWindow
    assert button.isEnabled()
    button.click()
    qtbot.waitUntil(lambda: f.RefWindow is not first and f.RefWindow.isVisible())
    f.RefWindow.close()
    f.no_reference_radio.click()
    assert not button.isEnabled()


def test_reopened_filter_keeps_the_applied_design(desk, qtbot):
    form = desk.form
    form.yes_radio.click()
    dialog = form.filterWindow
    dialog.type_filter.setCurrentText("IIR")
    dialog.designbox_iir.setCurrentText("Butterworth")
    dialog.typebox_iir.setCurrentText("bandpass")
    dialog.order_iir.setText("4")
    dialog.fc1_line_iir.setText("5")
    dialog.fc2_line_iir.setText("12")
    dialog.save_button.click()
    assert "IIR Butterworth bandpass · order 4 · 5–12 Hz" in desk.summary.text()
    form.yes_radio.click()
    dialog = form.filterWindow
    assert dialog.type_filter.currentText() == "IIR" and dialog.iir_widget.isVisibleTo(dialog)
    assert dialog.typebox_iir.currentText() == "bandpass" and dialog.fc2_line_iir.text() == "12"
    dialog.order_iir.setText("8")
    dialog.close()
    form.yes_radio.click()
    assert form.filterWindow.order_iir.text() == "4"
    form.filterWindow.close()


def test_filter_summary_names_the_fir_design(desk, qtbot):
    form = desk.form
    form.yes_radio.click()
    dialog = form.filterWindow
    dialog.cutoff_fir.setText("2.5")
    dialog.save_button.click()
    assert "FIR Hamming lowpass · order 10 · 2.5 Hz" in desk.summary.text()


@pytest.mark.parametrize("board", [0, 1])
@pytest.mark.parametrize(
    "num, den, expected",
    [
        ("[0, 0, 0, 0.2]", "[1, -1.2, 0.4]", "Stable, M(1) = 1<"),
        ("[0, 0.5]", "[1, -1.5]", "Unstable M(q): a pole lies outside the unit circle"),
        ("[0, 0.4]", "[1, -0.5]", "M(1) = 0.8: the output settles away from the reference"),
    ],
)
def test_ddc_summary_checks_the_reference_model(desk, board, num, den, expected):
    desk.family.setCurrentIndex(board)
    desk.buttons.button(6).click()
    desk.form.lineEdit_num_M.setText(num)
    desk.form.lineEdit_den_M.setText(den)
    desk.sync()
    assert expected in desk.summary.text()


@pytest.mark.parametrize("board", [0, 1])
def test_ddc_summary_names_the_offline_method(desk, board):
    desk.family.setCurrentIndex(board)
    desk.buttons.button(6).click()
    desk.form.lineEdit_u_data_path.setText("u.dat")
    desk.form.lineEdit_y_data_path.setText("y.dat")
    desk.sync()
    assert "Open loop" in desk.summary.text()
    desk.form.lineEdit_r_data_path.setText("r.dat")
    desk.sync()
    assert "Closed loop" in desk.summary.text()


def board_time(valid=True, **counters):
    parser = SimpleNamespace(
        dropped_frames=0, checksum_errors=0, rejected=0, late_outputs=0, overflow=0, timeouts=0
    )
    vars(parser).update({k: v for k, v in counters.items() if hasattr(parser, k)})
    return SimpleNamespace(
        valid=valid,
        parser=parser,
        complete=counters.get("complete", True),
        regular=counters.get("regular", True),
        overruns=counters.get("overruns", 0),
    )


def ni_time(**fields):
    return SimpleNamespace(
        **dict(dict(dropped=0, host_overruns=0, error=None, paired=True), **fields)
    )


@pytest.mark.parametrize(
    "result, lines",
    [
        (
            SimpleNamespace(path="/data/run", save=True, timing=board_time()),
            ["Saved to /data/run", "Timing   Valid"],
        ),
        (
            SimpleNamespace(
                path="/data/run",
                save=False,
                timing=board_time(
                    False, dropped_frames=3, late_outputs=1, overruns=2, complete=False
                ),
            ),
            [
                "Data in memory only",
                "Timing   3 dropped · 1 late output · 2 host overruns · incomplete",
            ],
        ),
        (SimpleNamespace(timing=None, ni_timing=ni_time()), ["Timing   Valid"]),
        (
            SimpleNamespace(timing=None, ni_timing=ni_time(dropped=4, error="device unplugged")),
            ["Timing   4 dropped · error: device unplugged"],
        ),
        (
            SimpleNamespace(
                save=True,
                path="/s",
                timing=None,
                ni_timing=None,
                pid_parameters={"A0": [1.2, 0.5, 0.1]},
            ),
            ["Saved to /s", "Ziegler–Nichols A0   Kp 1.2 · Ki 0.5 · Kd 0.1"],
        ),
        (
            SimpleNamespace(pid_parameters={"A0": [0, 0, 0]}),
            ["Ziegler–Nichols A0   Tuning result unavailable"],
        ),
    ],
)
def test_session_end_notice_reports_where_and_how_well(desk, result, lines):
    desk.family.setCurrentIndex(1)
    desk.execute(lambda: setattr(desk.window, "fetched_object", result))
    text = desk.notice.text()
    assert text.startswith("Session complete") and all(line in text for line in lines)
    if getattr(result, "pid_parameters", None):
        assert text.splitlines()[1].startswith("Ziegler–Nichols")
    assert desk.notice.isVisible() and not desk.notice.isModal()
    assert desk.status.text().startswith("Session complete")


def test_no_notice_when_the_session_returns_nothing(desk):
    desk.execute(lambda: None)
    assert desk.notice is None or not desk.notice.isVisible()


@pytest.mark.parametrize(
    "state, heading, icon",
    [
        ("STOPPED", "Session cancelled", QtWidgets.QMessageBox.Warning),
        ("FAILED", "Session failed", QtWidgets.QMessageBox.Critical),
        ("FINISHED", "Session complete", QtWidgets.QMessageBox.Information),
    ],
)
def test_ni_ncbt_reports_outcome_and_partial_samples(
    desk, monkeypatch, state, heading, icon, qtbot
):
    from pydaq.guis.data_driven_control_nidaq_window_dialog import (
        Data_Driven_Control_NIDAQ_Window_Dialog,
    )

    error = "Input read failed" if state == "FAILED" else None
    result = {
        "state": state,
        "error": error,
        "data": {"collection_time": [0, 1], "control_time": [0]},
    }

    def return_result(dialog):
        qtbot.addWidget(dialog)
        dialog.result = result

    monkeypatch.setattr(Data_Driven_Control_NIDAQ_Window_Dialog, "exec", return_result)
    desk.family.setCurrentIndex(1)
    desk.buttons.button(6).click()
    desk.form.yes_simulate_radio.setChecked(True)
    desk.sync()
    desk.execute(desk.form.show_graph_window)

    assert desk.notice.windowTitle() == heading and desk.notice.icon() == icon
    assert desk.status.text().startswith(heading)
    assert "Collection 2 samples" in desk.notice.text() and "Control 1 sample" in desk.notice.text()
    if error:
        assert error in desk.notice.text()


@pytest.mark.parametrize("board", [0, 1])
def test_manual_prbs_voltage_range_is_offered_only_on_nidaq(desk, monkeypatch, board):
    from pydaq.guis.prbs_config_widget import PRBSConfig_W

    seen = []

    def accept(dialog):
        seen.append(not dialog.low_in.isHidden())
        if not dialog.low_in.isHidden():
            dialog.high_in.setValue(2.5)
            dialog.low_in.setValue(3)  # cannot pass the high level
            assert dialog.low_in.value() < 2.5
            dialog.low_in.setValue(-1)
        else:
            dialog.auto_design.setChecked(True)
            assert not dialog.low_in.isHidden()
            assert dialog.low_in.minimum() == 0
            assert dialog.high_in.maximum() == 5
            dialog.auto_design.setChecked(False)
            assert dialog.low_in.isHidden()
        return 1

    desk.family.setCurrentIndex(board)
    desk.buttons.button(3).click()
    desk.form.automatic_prbs = False
    monkeypatch.setattr(PRBSConfig_W, "exec", accept)
    desk.form.open_sig_config()
    assert seen == [bool(board)]
    if board:
        assert (desk.form.prbs_low, desk.form.prbs_high) == (-1, 2.5)
        desk.sync()
        assert "-1 → 2.5 V" in desk.summary.text()


@pytest.mark.parametrize("board", [0, 1])
def test_identification_summary_shows_the_method_and_planned_split(desk, board):
    desk.family.setCurrentIndex(board)
    desk.buttons.button(3).click()
    form = desk.form
    form.automatic_prbs = False
    form.Ts_in.setValue(0.1)
    form.sesh_dur_in.setValue(10)
    form.save_time_in.setValue(0)
    form.perc_value = 30
    desk.sync()
    summary = desk.summary.text()
    assert "FROLS" in summary and "AIC" in summary
    expected = "70 training / 31 validation" if board else "69 training / 30 validation"
    assert expected in summary
    form.no_save_radio.click()
    form.save_time_in.setValue(1)
    summary = desk.summary.text()
    assert "Start identification at" in summary and ">1 s<" in summary


@pytest.mark.parametrize("board", [0, 1])
def test_identification_waits_until_training_and_validation_fit(desk, board, qtbot):
    desk.family.setCurrentIndex(board)
    desk.buttons.button(3).click()
    f = desk.form
    f.automatic_prbs = False
    with qtbot.capture_exceptions() as raised:
        f.Ts_in.setValue(0)
    assert not raised and not desk.actions.isEnabled()
    assert desk.status.text() == "Sample period must be greater than 0 s."
    f.Ts_in.setValue(0.1)
    f.sesh_dur_in.setValue(2)
    f.save_time_in.setValue(1.5)
    assert not desk.actions.isEnabled()
    assert "samples for training" in desk.status.text()
    f.sesh_dur_in.setValue(20)
    assert desk.actions.isEnabled()


@pytest.mark.parametrize("board", [0, 1])
def test_excitation_dialog_previews_the_prbs(desk, monkeypatch, board):
    import numpy as np

    from pydaq.guis.prbs_config_widget import PRBSConfig_W
    from pydaq.utils.signals import Signal

    seen = {}

    def look(dialog):
        x, y = dialog.preview._curves["prbs"].getData()
        seen["first"] = (len(x), set(np.round(y, 6)))
        dialog.ui.prbs_bits_in.setValue(9)
        seen["after"] = dialog.preview._curves["prbs"].getData()[1]
        seen["text"] = dialog.context.text()
        return 0

    desk.family.setCurrentIndex(board)
    desk.buttons.button(3).click()
    desk.form.automatic_prbs = False
    desk.form.Ts_in.setValue(0.1)
    desk.form.sesh_dur_in.setValue(20)
    monkeypatch.setattr(PRBSConfig_W, "exec", look)
    desk.form.open_sig_config()
    assert seen["first"] == (201, {0.0, 5.0})
    expected = Signal(9, desk.form.signal_seed, desk.form.signal_var_tb).prbs_final(201, 5, 0)
    np.testing.assert_array_equal(seen["after"], expected)
    assert "511 samples" in seen["text"] and "0.39 periods" in seen["text"]


@pytest.mark.parametrize("board", [0, 1])
def test_offline_preflight_requires_three_usable_periods(desk, board):
    desk.family.setCurrentIndex(board)
    desk.buttons.button(3).click()
    form = desk.form
    form.automatic_prbs = False
    form.signal_bits, form.signal_var_tb = 6, 1
    form.Ts_in.setValue(0.01)
    form.save_time_in.setValue(0)
    form.offline_selection.setChecked(True)
    form.sesh_dur_in.setValue(1.26)
    desk.sync()
    assert not desk.actions.isEnabled() and "at least 3" in desk.status.text()
    form.sesh_dur_in.setValue(1.88 if board else 1.90)
    assert desk.actions.isEnabled()
    assert "63 training / 63 validation / 63 test" in desk.summary.text()


def test_arduino_step_preview_labels_pwm_endpoints(desk):
    desk.family.setCurrentIndex(0)
    desk.buttons.button(2).click()
    preview = desk.forms.currentWidget().findChild(QtWidgets.QLabel, "stepPreview")
    assert "PWM 0–255" in preview.accessibleName()
