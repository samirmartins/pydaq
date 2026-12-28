"""Industrial Workbench actions and engineering-unit waveform editors."""

import numpy as np
import pytest

from pydaq.backends import TagSpec
from pydaq.guis.excitation_editor import _ExcitationEditor
from pydaq.guis.signal_generation_sources import (
    SIGNAL_SOURCE_LABELS,
    _SimpleWaveformEditor,
    generate_source_waveform,
)
from pydaq.pydaq_global import PYDAQ_Global_GUI
from tests.unit.test_industrial_sessions import plant


@pytest.mark.parametrize("kind", [kind for kind in SIGNAL_SOURCE_LABELS if kind != "file"])
def test_all_builtin_industrial_sources_keep_engineering_units(kind):
    signal, summary = generate_source_waveform(kind, 0.02, 2.0, (4, 20), unit="mA")
    assert len(signal) > 10 and np.all((signal >= 4) & (signal <= 20))
    assert " V" not in summary


def test_signal_and_excitation_editors_show_real_units(qtbot):
    simple = _SimpleWaveformEditor("sine", 0.05, 2.0, (4, 20), unit="mA")
    advanced = _ExcitationEditor("chirp", 0.05, 2.0, (4, 20), unit="mA")
    for editor in (simple, advanced):
        qtbot.addWidget(editor)
        assert "mA" in editor.context.text()
        assert " V" not in editor.context.text()
        assert (
            "mA"
            in editor.preview._panels[next(iter(editor.preview._panels))].getAxis("left").labelText
        )
        assert editor.apply.isEnabled()


@pytest.fixture
def connected_workbench(qtbot):
    win = PYDAQ_Global_GUI()
    qtbot.addWidget(win)
    wb = win.workbench
    state = wb.industrial_states["opcua"]
    b = plant()
    state.set_connection(
        backend=b,
        input_tags=[TagSpec("y", "pv", "input", unit="cm")],
        output_tags=[TagSpec("u", "mv", "output", unit="mA", min_eng=0, max_eng=10)],
    )
    wb.family.setCurrentIndex(wb.family.findData("opcua"))
    try:
        yield win, wb
    finally:
        if wb.notice:
            wb.notice.close()
        state.disconnect()


def test_file_source_and_iir_acquisition_via_workbench(connected_workbench, tmp_path):
    from PySide6.QtCore import QSignalBlocker

    win, wb = connected_workbench
    path = tmp_path / "signal.dat"
    np.savetxt(path, [1, 2, 3, 4])
    for idx in (1, 2):
        wb.buttons.button(idx).setChecked(True)
        wb.navigate()
        f = wb.form
        f.Ts_in.setValue(0.02)
        f.no_plot_radio.setChecked(True)
        f.signal_source_combo.setCurrentIndex(f.signal_source_combo.findData("file"))
        if idx == 1:
            f.path_line_edit.setText(str(path))
            f.out_range_min_in.setValue(0)
            f.out_range_max_in.setValue(5)
            f.save_timestamps.setChecked(False)
        else:
            f.stimulus_file_edit.setText(str(path))
            f.step_range_min_in.setValue(0)
            f.step_range_max_in.setValue(5)
            f.no_save_radio.setChecked(True)
        wb.sync()
        assert wb.actions.isEnabled(), wb.status.text()
        previous = win.fetched_object
        wb.execute(f.run_operation)
        result = win.fetched_object
        assert result is not previous, wb.status.text()
        assert (result.sent_data_history["u"] if idx == 1 else result.input["u"]) == [1, 2, 3, 4]
        wb.notice.close()
    wb.buttons.button(0).setChecked(True)
    wb.navigate()
    f = wb.form
    f.Ts_in.setValue(0.02)
    f.sesh_dur_in.setValue(0.2)
    f.no_save_radio.setChecked(True)
    f.no_plot_radio.setChecked(True)
    f.filter = "IIR"
    f.orderiir, f.type_irr, f.design_iir, f.cutoffiir = 2, "lowpass", "Butterworth", 2
    with QSignalBlocker(f.yes_radio):
        f.yes_radio.setChecked(True)
    wb.sync()
    wb.execute(f.run_operation)
    assert win.fetched_object.data_filtered["y"]
    wb.notice.close()


def test_industrial_ddc_failure_is_visible_in_workbench(connected_workbench):
    win, wb = connected_workbench
    wb.buttons.button(6).setChecked(True)
    wb.navigate()
    wb.form.no_save_radio.setChecked(True)
    wb.sync()
    assert wb.actions.isEnabled(), wb.status.text()
    wb.execute(
        lambda: win.fetch_object({"state": "FAILED", "error": "Safety stop failed", "data": {}})
    )
    assert wb.notice.windowTitle() == "Session failed"
    assert "Safety stop failed" in wb.notice.text()


def test_pid_uses_mapped_feedback_unit_not_legacy_voltage_calibration(
    connected_workbench, qtbot, monkeypatch
):
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    win, wb = connected_workbench
    wb.buttons.button(4).setChecked(True)
    wb.navigate()
    form = wb.form
    form.doubleSpinBox_period.setValue(0.05)
    form.doubleSpinBox_setpoint.setValue(3)
    form.no_save_radio.setChecked(True)
    form.lineEdit_equationuv.setText("2*x")
    form.lineEdit_equationvu.setText("2*x")

    def interact(dialog):
        try:
            qtbot.waitUntil(lambda: dialog.buffer.count >= 3)
            assert "cm" in dialog.plot_widget._panels["output"].getAxis("left").labelText
            assert "mA" in dialog.plot_widget._panels["control"].getAxis("left").labelText
            assert "cm" in dialog.doubleSpinBox_SetpointDialog.suffix()
            assert dialog.pid.feedback_calibrated == 1
            dialog.doubleSpinBox_KpDialog.setValue(0.5)
            dialog.pushButton_apply.click()
            qtbot.waitUntil(lambda: dialog.pid.Kp == 0.5)
        finally:
            dialog.go_back()

    monkeypatch.setattr(PID_Control_Window_Dialog, "exec", interact)
    wb.sync()
    assert wb.actions.isEnabled(), wb.status.text()
    wb.execute(form.run_operation)
    assert win.fetched_object.Kp == 0.5
