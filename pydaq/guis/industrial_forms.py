"""Full-parity Workbench form adapters and benchmark dialog for OPC UA & Modbus."""

from __future__ import annotations

from typing import Any

import numpy as np
from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

from pydaq.backends import InterlockChecker, benchmark_industrial

from .data_acquisition_nidaq_widget import DataAcquisition_NIDAQ_Widget
from .data_driven_control_nidaq_widget import Data_Driven_Control_NIDAQ_Widget
from .industrial_dialogs import IndustrialConnectionState, SafetyPolicyDialog
from .lqr_control_nidaq_widget import LQRControl_NIDAQ_Widget
from .open_loop_experiment_nidaq_widget import OpenLoopExperiment_NIDAQ_Widget
from .pid_control_nidaq_widget import PID_Control_NIDAQ_Widget
from .signal_generation_nidaq_widget import SignalGeneration_NIDAQ_Widget
from .system_identification_nidaq_widget import SystemIdentification_NIDAQ_Widget

INDUSTRIAL_FORM_FACTORIES: dict[str, type[W.QWidget]] = {
    "get": DataAcquisition_NIDAQ_Widget,
    "send": SignalGeneration_NIDAQ_Widget,
    "step": OpenLoopExperiment_NIDAQ_Widget,
    "model": SystemIdentification_NIDAQ_Widget,
    "pid": PID_Control_NIDAQ_Widget,
    "lqr": LQRControl_NIDAQ_Widget,
    "ddc": Data_Driven_Control_NIDAQ_Widget,
}


def _channels(form, key, tags):
    combo = getattr(form, key + "_combo", None)
    if combo is None:
        return
    names = [t.name for t in tags]
    if getattr(combo, "_names", None) == names:
        return
    combo._names = names
    prefix = key.removesuffix("_channel")
    menu = getattr(form, prefix + "_menu", None)
    with C.QSignalBlocker(combo):
        if menu is None:
            old = combo.currentText()
            combo.clear()
            combo.addItems(names)
            if old in names:
                combo.setCurrentText(old)
            return
        menu.clear()
        actions = []
        setattr(form, prefix + "_actions", actions)

        def selected():
            return [a.text() for a in actions if a.isChecked()]

        setattr(form, "get_selected_" + ("channels" if prefix == "channel" else prefix), selected)

        def update():
            combo.lineEdit().setText(", ".join(selected()))

        for name in names:
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(True)
            actions.append(action)
            action.toggled.connect(update)
        update()


def sync_industrial_form_tags(form: Any, state: IndustrialConnectionState) -> None:
    """Preserve the operator's channel subset across summary updates."""
    key = form._industrial_op_key
    _channels(form, "ai_channel", state.input_tags)
    _channels(form, "ao_channel", state.output_tags)
    _channels(form, "channel", state.output_tags if key == "send" else state.input_tags)
    form.engineering_unit = (
        state.output_tags[0].unit if state.output_tags and key != "get" else state.primary_unit
    ) or "EU"
    for label, name in getattr(form, "_unit_labels", []):
        label.setText(f"{name} ({form.engineering_unit})")
        label.buddy().setAccessibleName(label.text())
    for attr in ("signal_preview", "open_loop_preview"):
        if hasattr(form, attr):
            getattr(form, attr).engineering_unit = form.engineering_unit
    if hasattr(form, "step_preview_label"):
        form.step_preview_label.refresh()
    for name in (
        "label_nidaq",
        "widget_nidaq",
        "label_terminal",
        "widget_terminal_config",
        "terminal_config_combo",
    ):
        if hasattr(form, name):
            getattr(form, name).hide()

    # Update device_combo text so Workbench sees connected endpoint cleanly
    if hasattr(form, "device_combo"):
        label = state.endpoint_label if state.is_connected else ""
        with C.QSignalBlocker(form.device_combo):
            form.device_combo.clear()
            if label:
                form.device_combo.addItem(label, label)
                form.device_combo.setCurrentIndex(0)


def create_industrial_form(
    op_key: str,
    state: IndustrialConnectionState,
    window: Any,
) -> W.QWidget:
    """Instantiate a full-parity Workbench form adapted for an industrial DeviceBackend."""
    factory = INDUSTRIAL_FORM_FACTORIES[op_key]
    form: Any = factory(window, skip_device_scan=True)
    form._unit_labels = []
    form._industrial_state = state
    form._industrial_op_key = op_key
    form.engineering_unit = state.primary_unit
    form.hide()

    # Hide NI-DAQ-only terminal configuration selector and its label
    if hasattr(form, "terminal_config_combo"):
        form.terminal_config_combo.hide()
        for lbl in form.findChildren(W.QLabel):
            if "terminal" in lbl.text().lower():
                lbl.hide()

    # Widen spinbox ranges from voltage (-10..10 V) to arbitrary engineering units
    for attr in (
        "step_range_min_in",
        "step_range_max_in",
        "doubleSpinBox_setpoint",
        "out_range_min_in",
        "out_range_max_in",
    ):
        if hasattr(form, attr):
            getattr(form, attr).setRange(-1e6, 1e6)

    form.open_safety_dialog = lambda: SafetyPolicyDialog(state, parent=form).exec()
    form.run_operation = lambda: run_industrial_form(op_key, form, state, window)

    sync_industrial_form_tags(form, state)
    return form


def _read_plot_mode(form: Any) -> str:
    if hasattr(form, "yes_rt_plot_radio") and form.yes_rt_plot_radio.isChecked():
        return "realtime"
    if hasattr(form, "yes_ate_plot_radio") and form.yes_ate_plot_radio.isChecked():
        return "end"
    return "no"


def selected_io(form):
    state = form._industrial_state
    if not state.is_connected:
        raise RuntimeError(f"{state.protocol.upper()} backend is not connected.")

    def tags(key, all_tags):
        if hasattr(form, "channel_combo"):
            names = form.get_selected_channels()
        elif hasattr(form, "get_selected_" + key):
            names = getattr(form, "get_selected_" + key)()
        else:
            names = [getattr(form, key + "_channel_combo").currentText()]
        return [tag for tag in all_tags if tag.name in names]

    lock = InterlockChecker(state.interlock_tag, state.expected_ok) if state.interlock_tag else None
    return state.backend, tags("ai", state.input_tags), tags("ao", state.output_tags), lock


def _compute_filter_coefs(form, ts):
    if form.No_radio.isChecked():
        return None
    if not form.filter:
        raise ValueError("Configure a digital filter first.")
    from .filter_helpers import design_filter

    coefs = design_filter(form, 1 / ts)
    if form.filter == "FIR":
        form.fir_coeff = coefs
    else:
        form.b, form.a = coefs
    return coefs


def run_industrial_form(
    op_key: str,
    form: Any,
    state: IndustrialConnectionState,
    window: Any,
) -> Any:
    """Execute a full-parity Workbench form against ``state.backend`` (or Simulation)."""
    # Preserve native Simulation mode on Control forms (PID / LQR / DDC)
    if hasattr(form, "yes_simulate_radio") and form.yes_simulate_radio.isChecked():
        if op_key in ("pid", "ddc"):
            return form.show_graph_window()
        if op_key == "lqr":
            return form.start_func_LQR_Control()

    backend, inputs, outputs, interlock = selected_io(form)
    period_w = getattr(form, "Ts_in", None) or getattr(form, "doubleSpinBox_period", None)
    ts = float(period_w.value()) if period_w is not None else 0.2
    dur_w = getattr(form, "sesh_dur_in", None)
    duration = float(dur_w.value()) if dur_w is not None else 10.0
    save = bool(hasattr(form, "yes_save_radio") and form.yes_save_radio.isChecked())
    plot_mode = _read_plot_mode(form)
    path = form.path_line_edit.text().strip() if hasattr(form, "path_line_edit") else ""

    if op_key == "get":
        from pydaq.data_acquisition import DataAcquisition

        obj = DataAcquisition(ts=ts, session_duration=duration, plot_mode=plot_mode, save=save)
        if path:
            obj.path = path
        obj.data_acquisition_backend(
            backend,
            inputs,
            filter_coefs=_compute_filter_coefs(form, ts),
            interlock=interlock,
        )
        if len(obj.coeffs) and plot_mode != "no":
            form.frequency_response(obj)
        form.signals.returned.emit(obj)
        return obj

    if op_key == "send":
        from pydaq.signal_generation import SignalGeneration
        from pydaq.utils.base import get_default_desktop_path

        from .widget_common import prepare_signal_matrix

        low, high = form.out_range_min_in.value(), form.out_range_max_in.value()
        if form.signal_source_combo.currentData() == "file":
            wave = prepare_signal_matrix(path, outputs, low=low, high=high)
            from pathlib import Path

            path = str(Path(path).parent)
        else:
            signal = _waveform(form, ts, form.signal_duration_in.value(), low, high)
            wave = np.tile(signal[:, None], (1, len(outputs)))
            path = get_default_desktop_path()
        obj = SignalGeneration(
            data=wave,
            ts=ts,
            ao_min=low,
            ao_max=high,
            plot_mode=plot_mode,
            save=form.save_timestamps.isChecked(),
        )
        obj.path = path
        obj.signal_generation_backend(backend, outputs, interlock=interlock)
        form.signals.returned.emit(obj)
        return obj

    if op_key == "step":
        from pydaq.open_loop_experiment import OpenLoopExperiment

        obj = OpenLoopExperiment(
            ts=ts,
            session_duration=duration,
            step_time=float(form.step_on_s_in.value()),
            step_min=float(form.step_range_min_in.value()),
            step_max=float(form.step_range_max_in.value()),
            plot_mode=plot_mode,
            save=save,
        )
        if path:
            obj.path = path
        source = form.signal_source_combo.currentData()
        obj.calculate_pid = source == "step" and form.yes_pid_radio.isChecked()
        obj.sintony_type = form.PID_comboBox.currentIndex()
        if source != "step":
            low, high = sorted((obj.step_min, obj.step_max))
            if source == "file":
                from .widget_common import load_open_loop_stimulus_file

                obj.input_signal = load_open_loop_stimulus_file(
                    form.stimulus_file_edit.text(), low, high, unit=form.engineering_unit
                )
            else:
                obj.input_signal = _waveform(form, ts, duration, low, high)
        obj.open_loop_experiment_backend(backend, inputs, outputs, interlock=interlock)
        form.signals.returned.emit(obj)
        return obj

    if op_key == "model":
        from pydaq.system_identification import SystemIdentification

        from .prbs_helpers import apply_identification_prbs, identification_model_arguments
        from .widget_common import populate_sysid_common

        args = identification_model_arguments(form)
        obj = SystemIdentification(**args)
        apply_identification_prbs(form, obj)
        populate_sysid_common(form, obj)
        obj.path = path
        obj._industrial_io = (backend, inputs, outputs, interlock)
        if form.identification_mode.currentData() == "live":
            from .live_identification import run_live_identification

            obj.channels = [t.name for t in inputs]
            obj.ao_channels = [t.name for t in outputs]
            run_live_identification(obj, "industrial", args, form.window())
        else:
            obj.system_identification_backend(backend, inputs, outputs, interlock=interlock)
        form.signals.returned.emit(obj)
        return obj

    if op_key == "pid":
        from .pid_control_window_dialog import PID_Control_Window_Dialog
        from .widget_common import launch_pid_dialog, validate_save_path

        form.simulate = False
        form.path = validate_save_path(form)
        form.channels, form.ao_channels = [inputs[0].name], [outputs[0].name]

        def create_dialog():
            dialog = PID_Control_Window_Dialog()
            dialog.backend_args = (backend, inputs[0], outputs[0], interlock)
            return dialog

        return launch_pid_dialog(
            form, create_dialog, board="industrial", hardware_id=state.endpoint_label, terminal=""
        )

    if op_key == "lqr":
        from pydaq.lqr_control import LQRControl

        from .lqr_widget_helpers import build_lqr_controller, validate_lqr_dimensions

        obj = build_lqr_controller(form, LQRControl)
        validate_lqr_dimensions(form, len(inputs), len(outputs), hardware_labels=False)
        obj.lqr_control_backend(backend, inputs, outputs, interlock=interlock)
        form.signals.returned.emit(obj)
        return obj

    from .excitation_editor import copy_excitation_settings
    from .industrial_cycle import Data_Driven_Control_Industrial_Window_Dialog

    if len(inputs) != 1 or len(outputs) != 1:
        raise ValueError("Select one input and one output for data-driven control.")
    dialog = Data_Driven_Control_Industrial_Window_Dialog(
        backend, inputs[0], outputs[0], interlock, form
    )
    dialog.set_parameters(
        state.endpoint_label,
        inputs[0].name,
        outputs[0].name,
        "",
        ts,
        form.doubleSpinBox_setpoint.value(),
        form._beta(),
        form._vec(form.lineEdit_num_M, "num_M"),
        form._vec(form.lineEdit_den_M, "den_M"),
        form.spinBox_l.value(),
        False,
        form.lineEdit_numerator.text(),
        form.lineEdit_denominator.text(),
        path,
        save,
    )
    dialog.setWindowTitle("NCbT / " + state.protocol.upper())
    dialog.edit_rho.setPlainText(form.plainTextEdit_rho.toPlainText())
    copy_excitation_settings(form, dialog)
    dialog.exec()
    copy_excitation_settings(dialog, form)
    if dialog.result:
        form.signals.returned.emit(dialog.result)
    return dialog.result


def _waveform(form, ts, duration, low, high):
    from .signal_generation_sources import generate_source_waveform

    kind = form.signal_source_combo.currentData()
    return generate_source_waveform(
        kind,
        ts,
        duration,
        (low, high),
        params=form.signal_source_settings.get(kind),
        unit=form.engineering_unit,
    )[0]


class _BenchmarkThread(C.QThread):
    def __init__(self, dialog, options):
        super().__init__(dialog)
        from pydaq.utils.streaming import StopEvent

        self.stop = StopEvent()
        self.options = options
        self.report = {}
        self.error = ""

    def run(self):
        try:
            self.report = benchmark_industrial(**self.options, stop_event=self.stop)
        except Exception as exc:
            self.error = str(exc)


class IndustrialBenchmarkDialog(W.QDialog):
    measured = C.Signal()
    """Benchmark RTT, Fieldbus macrocycle, and recommended Ts on OPC UA / Modbus."""

    def __init__(
        self,
        state: IndustrialConnectionState | None = None,
        parent: W.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state if state is not None else IndustrialConnectionState(protocol="opcua")
        self.setWindowTitle(f"Industrial Performance Benchmark ({self.state.protocol.upper()})")
        self.resize(500, 300)

        root = W.QVBoxLayout(self)
        form = W.QFormLayout()
        self.n_samples_spin = W.QSpinBox()
        self.n_samples_spin.setRange(5, 500)
        self.n_samples_spin.setValue(30)
        self.ts_spin = W.QDoubleSpinBox()
        self.ts_spin.setRange(0.01, 10.0)
        self.ts_spin.setDecimals(3)
        self.ts_spin.setValue(0.1)
        self.ts_spin.setSuffix(" s")
        form.addRow("Samples:", self.n_samples_spin)
        form.addRow("Target Ts:", self.ts_spin)
        root.addLayout(form)

        self.run_btn = W.QPushButton("Run Benchmark")
        self.results_label = W.QLabel("Click 'Run Benchmark' to measure RTT and macrocycle.")
        self.results_label.setWordWrap(True)
        root.addWidget(self.run_btn)
        root.addWidget(self.results_label, 1)

        from .presentation import style_dialog

        self.read_only = W.QCheckBox("Read-only (no writes)", checked=True)
        self.cancel_btn = W.QPushButton("Cancel", enabled=False)
        root.insertWidget(1, self.read_only)
        root.insertWidget(3, self.cancel_btn)
        self.worker = None
        self.run_btn.clicked.connect(self.start_benchmark)
        self.cancel_btn.clicked.connect(self.cancel)
        style_dialog(self)

    def cancel(self):
        if self.worker:
            self.worker.stop.set()

    def reject(self):
        self.cancel()
        if self.worker:
            self.worker.wait()
        super().reject()

    def _options(self):
        state = self.state
        period = self.ts_spin.value()
        return dict(
            backend=state.backend,
            inputs=list(state.input_tags),
            outputs=list(state.output_tags),
            test_write=not self.read_only.isChecked(),
            duration_s=period * self.n_samples_spin.value(),
            period_s=period,
            interlock=InterlockChecker(state.interlock_tag, state.expected_ok)
            if state.interlock_tag
            else None,
        )

    def start_benchmark(self):
        if not self.state.is_connected or not self.state.input_tags:
            self.results_label.setText("Connect and map an input tag first.")
            return
        self.worker = _BenchmarkThread(self, self._options())
        self.worker.finished.connect(self._complete)
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.worker.start()

    def _complete(self):
        self.run_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        if self.worker.error:
            self.results_label.setText(self.worker.error)
        else:
            self._report(self.worker.report)

    def run_benchmark(self) -> dict[str, Any]:
        if not self.state.is_connected or not self.state.input_tags:
            self.results_label.setText("Connect and map at least one input (PV) tag first.")
            return {}
        return self._report(benchmark_industrial(**self._options()))

    def _report(self, res):
        macro = (
            f"{res['estimated_macrocycle_s'] * 1000:.1f} ms"
            if res.get("estimated_macrocycle_s") is not None
            else "N/A"
        )
        rtt = res["read_rtt_ms"]
        self.state.last_rtt_ms = float(rtt["p50"])
        self.measured.emit()
        self.results_label.setText(
            f"Protocol: {res['protocol'].upper()} ({res['endpoint']})\n"
            f"Samples: {res['samples']} | Stale ratio: {res['stale_ratio'] * 100:.1f}%\n"
            f"Read RTT p50 / p99 / max: {rtt['p50']:.2f} / {rtt['p99']:.2f} / "
            f"{rtt['max']:.2f} ms\n"
            f"Detected macrocycle: {macro}\n"
            f"Recommended min Ts: {res['recommended_min_ts_s']:.3f} s"
        )
        return res
