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


def _set_combo_display(combo: Any, names: list[str]) -> None:
    """Update a channel combo box to display mapped industrial tag names."""
    text = ", ".join(names)
    with C.QSignalBlocker(combo):
        if combo.isEditable() and combo.lineEdit() is not None:
            combo.lineEdit().setText(text)
        else:
            combo.clear()
            if text:
                combo.addItem(text)
                combo.setCurrentIndex(0)


def sync_industrial_form_tags(form: Any, state: IndustrialConnectionState) -> None:
    """Sync mapped industrial PV/MV tags and engineering unit onto a Workbench form."""
    form.engineering_unit = state.primary_unit
    in_names = [t.name for t in state.input_tags]
    out_names = [t.name for t in state.output_tags]

    if hasattr(form, "ai_channel_combo"):
        _set_combo_display(form.ai_channel_combo, in_names)
    if hasattr(form, "ao_channel_combo"):
        _set_combo_display(form.ao_channel_combo, out_names)
    if hasattr(form, "channel_combo"):
        op_key = getattr(form, "_industrial_op_key", "get")
        _set_combo_display(form.channel_combo, out_names if op_key == "send" else in_names)

    # Keep channel_actions non-empty when tags exist so Workbench doesn't flag missing physical NI channels
    if hasattr(form, "channel_actions"):
        op_key = getattr(form, "_industrial_op_key", "get")
        form.channel_actions = list(out_names if op_key == "send" else in_names)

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
    form: Any = factory(window)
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
    for attr in ("step_range_min_in", "step_range_max_in", "doubleSpinBox_setpoint"):
        if hasattr(form, attr):
            getattr(form, attr).setRange(-1e6, 1e6)

    # Override LQR/channel helpers to read mapped industrial tags
    form.get_selected_ai = lambda: [t.name for t in state.input_tags]
    form.get_selected_ao = lambda: [t.name for t in state.output_tags]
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


def _compute_filter_coefs(form: Any, ts: float) -> tuple[np.ndarray, np.ndarray] | None:
    if not (hasattr(form, "yes_radio") and form.yes_radio.isChecked()):
        return None
    settings = getattr(form, "filter_settings", None)
    if not settings:
        return None
    from pydaq.utils.discrete_filters import design_filter

    return design_filter(settings, fs=1.0 / ts)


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

    backend = state.backend
    if backend is None or not state.is_connected:
        raise RuntimeError(f"[PYDAQ] {state.protocol.upper()} backend is not connected.")

    period_w = getattr(form, "Ts_in", None) or getattr(form, "doubleSpinBox_period", None)
    ts = float(period_w.value()) if period_w is not None else 0.2
    dur_w = getattr(form, "sesh_dur_in", None)
    duration = float(dur_w.value()) if dur_w is not None else 10.0
    save = bool(hasattr(form, "yes_save_radio") and form.yes_save_radio.isChecked())
    plot_mode = _read_plot_mode(form)
    path = form.path_line_edit.text().strip() if hasattr(form, "path_line_edit") else ""
    interlock = InterlockChecker(state.interlock_tag) if state.interlock_tag is not None else None

    if op_key == "get":
        from pydaq.data_acquisition import DataAcquisition

        obj = DataAcquisition(ts=ts, session_duration=duration, plot_mode=plot_mode, save=save)
        if path:
            obj.path = path
        obj.data_acquisition_backend(
            backend,
            list(state.input_tags),
            filter_coefs=_compute_filter_coefs(form, ts),
            interlock=interlock,
        )
        window.fetched_object = obj
        return obj

    if op_key == "send":
        from pydaq.signal_generation import SignalGeneration

        ao_min = state.output_tags[0].min_eng if state.output_tags else 0.0
        ao_max = state.output_tags[0].max_eng if state.output_tags else 100.0
        ao_min_f = float(ao_min) if ao_min is not None else 0.0
        ao_max_f = float(ao_max) if ao_max is not None else 100.0
        wave = _resolve_send_waveform(form, ts, duration, ao_min_f, ao_max_f)
        obj = SignalGeneration(
            data=wave,
            ts=ts,
            ao_min=ao_min_f,
            ao_max=ao_max_f,
            plot_mode=plot_mode,
            save=save,
        )
        if path:
            obj.path = path
        obj.signal_generation_backend(backend, list(state.output_tags), interlock=interlock)
        window.fetched_object = obj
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
        obj.open_loop_experiment_backend(
            backend, list(state.input_tags), list(state.output_tags), interlock=interlock
        )
        window.fetched_object = obj
        return obj

    if op_key == "model":
        from pydaq.system_identification import SystemIdentification

        ao_min_f = float(getattr(form, "prbs_low", 0.0))
        ao_max_f = float(getattr(form, "prbs_high", 50.0))
        if state.output_tags and state.output_tags[0].min_eng is not None:
            ao_min_f = max(ao_min_f, float(state.output_tags[0].min_eng))
        if state.output_tags and state.output_tags[0].max_eng is not None:
            ao_max_f = min(ao_max_f, float(state.output_tags[0].max_eng))
        obj = SystemIdentification(
            ts=ts,
            session_duration=duration,
            ao_min=ao_min_f,
            ao_max=ao_max_f,
            degree=int(getattr(form, "degree", 1)),
            out_lag=int(getattr(form, "out_lag", 2)),
            inp_lag=int(getattr(form, "inp_lag", 2)),
            prbs_bits=int(getattr(form, "signal_bits", 5)),
            var_tb=int(getattr(form, "signal_var_tb", 2)),
            plot_mode=plot_mode,
            save=save,
        )
        if path:
            obj.path = path
        obj.system_identification_backend(
            backend, list(state.input_tags), list(state.output_tags), interlock=interlock
        )
        window.fetched_object = obj
        return obj

    if op_key == "pid":
        from pydaq.pid_control import PIDControl

        obj = PIDControl(
            Kp=float(form.doubleSpinBox_kp.value()),
            Ki=float(form.doubleSpinBox_ki.value()),
            Kd=float(form.doubleSpinBox_kd.value()),
            setpoint=float(form.doubleSpinBox_setpoint.value()),
            period=ts,
        )
        obj.pid_control_backend(
            backend, state.input_tags[0], state.output_tags[0], interlock=interlock
        )
        try:
            n_steps = max(1, int(round(min(duration, 1.0) / ts)))
            for _ in range(n_steps):
                obj.update_plot_backend()
        finally:
            obj.close_backend()
        window.fetched_object = obj
        return obj

    if op_key == "lqr":
        from pydaq.lqr_control import LQRControl

        n_in = len(state.input_tags)
        n_out = len(state.output_tags)
        obj = LQRControl(ts=ts, session_duration=duration, plot_mode=plot_mode, save=save)
        obj.A = form.A if getattr(form, "A", None) is not None else np.eye(n_in) * 0.9
        obj.B = form.B if getattr(form, "B", None) is not None else np.ones((n_in, n_out)) * 0.1
        obj.C = form.C if getattr(form, "C", None) is not None else np.eye(n_in)
        obj.D = form.D if getattr(form, "D", None) is not None else np.zeros((n_in, n_out))
        obj.Q = form.Q if getattr(form, "Q", None) is not None else np.eye(n_in)
        obj.R = form.R if getattr(form, "R", None) is not None else np.eye(n_out)
        if path:
            obj.path = path
        obj.lqr_control_backend(
            backend, list(state.input_tags), list(state.output_tags), interlock=interlock
        )
        window.fetched_object = obj
        return obj

    from pydaq.data_driven_control import DataDrivenControl, create_default_ncbt_basis

    obj = DataDrivenControl(
        rho=[0.6, -0.2],
        beta=create_default_ncbt_basis()[:2],
        setpoint=float(form.doubleSpinBox_setpoint.value()),
        period=ts,
    )
    obj.data_driven_control_backend(
        backend, state.input_tags[0], state.output_tags[0], interlock=interlock
    )
    try:
        n_steps = max(1, int(round(min(duration, 1.0) / ts)))
        for _ in range(n_steps):
            obj.update_plot_backend()
    finally:
        obj.close_backend()
    window.fetched_object = obj
    return obj


def _resolve_send_waveform(
    form: Any, ts: float, duration: float, ao_min: float, ao_max: float
) -> np.ndarray:
    """Read waveform from file if selected on the form, else generate a safe ramp."""
    if hasattr(form, "path_line_edit_signal"):
        sig_path = form.path_line_edit_signal.text().strip()
        if sig_path:
            try:
                arr = np.loadtxt(sig_path, dtype=float)
                if arr.size >= 2 and np.all(np.isfinite(arr)):
                    return arr
            except OSError:
                pass
    n_pts = max(2, int(round(duration / ts)))
    return np.linspace(ao_min, ao_max, n_pts)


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
