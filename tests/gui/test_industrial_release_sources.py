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


@pytest.mark.parametrize(
    "kind,update,match",
    [
        ("prbs", {"bits": 2}, "bits"),
        ("prbs", {"var_tb": 0}, "Samples per bit"),
        ("prbs", {"high": 21}, "mA"),
        ("sine", {"frequency": 0}, "Frequency"),
        ("sine", {"amplitude": -1}, "Amplitude"),
        ("sine", {"amplitude": 20}, "mA"),
        ("square", {"frequency": 0}, "Frequency"),
        ("square", {"duty": 101}, "Duty cycle"),
        ("square", {"low": 3}, "mA"),
    ],
)
def test_industrial_signal_editor_rejects_unsafe_or_invalid_parameters(kind, update, match):
    with pytest.raises(ValueError, match=match):
        generate_source_waveform(kind, 0.05, 1, (4, 20), update, unit="mA")


@pytest.mark.parametrize(
    "period,duration,bounds,match",
    [
        (0, 1, (4, 20), "Sample period"),
        (float("nan"), 1, (4, 20), "Sample period"),
        (0.05, 0, (4, 20), "Session duration"),
        (0.05, float("inf"), (4, 20), "Session duration"),
        (0.05, 1, (20, 4), "level"),
    ],
)
def test_builtin_sources_refuse_invalid_timing_and_range(period, duration, bounds, match):
    with pytest.raises(ValueError, match=match):
        generate_source_waveform("sine", period, duration, bounds, unit="mA")


@pytest.mark.parametrize("duty,expected", [(0, 4), (100, 20)])
def test_constant_duty_at_engineering_limits(duty, expected):
    wave, summary = generate_source_waveform(
        "square", 0.05, 1, (4, 20), {"duty": duty, "frequency": 10}, unit="mA"
    )
    assert np.all(wave == expected) and "Nyquist" in summary


@pytest.mark.parametrize("kind", ["prbs", "sine", "square"])
def test_arduino_builtin_sources_have_pwm_quantization(kind):
    wave, summary = generate_source_waveform(kind, 0.05, 1, (0, 5), arduino=True)
    np.testing.assert_allclose(wave * 255 / 5, np.round(wave * 255 / 5))
    assert "digital 0/5 V" in summary or "PWM (0–255)" in summary


def test_waveform_dialog_validation_and_accept(qtbot):
    dialog = _SimpleWaveformEditor("sine", 0.05, 1, (4, 20), unit="mA")
    qtbot.addWidget(dialog)
    dialog.fields["frequency"].setValue(0)
    dialog.refresh()
    assert not dialog.apply.isEnabled() and "Frequency" in dialog.context.text()
    dialog.accept()
    assert dialog.result() == 0
    dialog.fields["frequency"].setValue(2)
    dialog.refresh()
    dialog.accept()
    assert dialog.result() and dialog.parameters["frequency"] == 2


@pytest.mark.parametrize("kind", ["prbs", "square", "sine", "ternary"])
def test_operator_configures_signal_source_and_keeps_cancelled_settings(qtbot, monkeypatch, kind):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QComboBox

    from pydaq.guis.signal_generation_sources import open_source_editor

    owner = SimpleNamespace(
        signal_source_combo=QComboBox(), signal_source_settings={}, engineering_unit="mA"
    )
    qtbot.addWidget(owner.signal_source_combo)
    owner.signal_source_combo.addItem(kind, kind)
    owner.signal_source_combo.addItem("File", "file")

    def interact(dialog):
        assert dialog.apply.isEnabled()
        if kind == "prbs":
            dialog.fields["bits"].setValue(5)
            dialog.fields["var_tb"].setValue(3)
            dialog.fields["seed"].setValue(42)
        elif kind == "square":
            dialog.fields["duty"].setValue(30)
        elif kind == "sine":
            dialog.fields["phase"].setValue(45)
        else:
            dialog.fields["seed"].setValue(42)
        dialog.accept()
        return dialog.result()

    editor_cls = _ExcitationEditor if kind == "ternary" else _SimpleWaveformEditor
    monkeypatch.setattr(editor_cls, "exec", interact)
    assert open_source_editor(owner, 0.05, 2, (4, 20))
    saved = owner.signal_source_settings[kind].copy()
    monkeypatch.setattr(editor_cls, "exec", lambda dialog: 0)
    assert not open_source_editor(owner, 0.05, 2, (4, 20))
    assert owner.signal_source_settings[kind] == saved
    owner.signal_source_combo.setCurrentIndex(1)
    assert not open_source_editor(owner, 0.05, 2, (4, 20))


@pytest.mark.parametrize("operation", ["pid", "lqr", "ddc"])
def test_industrial_control_forms_preserve_native_simulation_mode(qtbot, monkeypatch, operation):
    from pydaq.guis.industrial_dialogs import IndustrialConnectionState
    from pydaq.guis.industrial_forms import create_industrial_form, run_industrial_form

    state = IndustrialConnectionState("opcua")
    win = PYDAQ_Global_GUI()
    qtbot.addWidget(win)
    form = create_industrial_form(operation, state, win)
    qtbot.addWidget(form)
    form.yes_simulate_radio.setChecked(True)
    calls = []
    method = "start_func_LQR_Control" if operation == "lqr" else "show_graph_window"
    monkeypatch.setattr(form, method, lambda: calls.append(operation))
    run_industrial_form(operation, form, state, win)
    assert calls == [operation] and state.backend is None


def test_14_industrial_forms_never_scan_a_ni_device_at_creation(qtbot, monkeypatch):
    from pydaq.guis.industrial_dialogs import IndustrialConnectionState
    from pydaq.guis.industrial_forms import INDUSTRIAL_FORM_FACTORIES, create_industrial_form

    win = PYDAQ_Global_GUI()
    qtbot.addWidget(win)

    def forbidden(*args, **kwargs):
        raise AssertionError("industrial form scanned NI hardware")

    for factory in INDUSTRIAL_FORM_FACTORIES.values():
        if hasattr(factory, "_nidaq_info"):
            monkeypatch.setattr(factory, "_nidaq_info", forbidden)
    for protocol in ("opcua", "modbus"):
        state = IndustrialConnectionState(protocol)
        for key in INDUSTRIAL_FORM_FACTORIES:
            form = create_industrial_form(key, state, win)
            qtbot.addWidget(form)
            assert form._industrial_state is state and not form.device_combo.count()
