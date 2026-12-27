"""Shared parameterized Workbench forms and benchmark dialog for OPC UA & Modbus."""

from __future__ import annotations

from typing import Any

import numpy as np
from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

from pydaq.backends import InterlockChecker, benchmark_industrial
from pydaq.utils.base import get_default_desktop_path

from .industrial_dialogs import IndustrialConnectionState, SafetyPolicyDialog


class IndustrialOperationForm(W.QWidget):
    """Clean, parameterized operation form shared by OPC UA and Modbus in the Workbench."""

    changed = C.Signal()

    def __init__(
        self,
        op_key: str = "get",
        state: IndustrialConnectionState | None = None,
        window: Any = None,
        parent: W.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.op_key = op_key
        self.state = state if state is not None else IndustrialConnectionState(protocol="opcua")
        self.window = window
        self.engineering_unit = self.state.primary_unit

        root = W.QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(12)

        # Tags & safety summary card
        tag_box = W.QGroupBox("Mapped Industrial Tags & Safety")
        tag_lay = W.QVBoxLayout(tag_box)
        self.tags_summary_label = W.QLabel("Connect and map tags using the device bar above.")
        self.tags_summary_label.setWordWrap(True)
        btn_row = W.QHBoxLayout()
        self.safety_btn = W.QPushButton("Safety & Safe-Stop Policy…")
        self.safety_btn.clicked.connect(self.open_safety_dialog)
        btn_row.addWidget(self.safety_btn)
        btn_row.addStretch(1)
        tag_lay.addWidget(self.tags_summary_label)
        tag_lay.addLayout(btn_row)
        root.addWidget(tag_box)

        # Common timing controls
        form = W.QFormLayout()
        self.Ts_in = W.QDoubleSpinBox()
        self.Ts_in.setRange(0.01, 60.0)
        self.Ts_in.setDecimals(3)
        self.Ts_in.setSingleStep(0.05)
        self.Ts_in.setValue(0.2)
        self.Ts_in.setSuffix(" s")
        form.addRow("Sample Period (Ts):", self.Ts_in)

        self.sesh_dur_in = W.QDoubleSpinBox()
        self.sesh_dur_in.setRange(0.05, 86400.0)
        self.sesh_dur_in.setDecimals(2)
        self.sesh_dur_in.setValue(10.0)
        self.sesh_dur_in.setSuffix(" s")
        form.addRow("Session Duration:", self.sesh_dur_in)

        self._build_operation_fields(form)

        # Plot mode radios
        plot_row = W.QHBoxLayout()
        self.yes_rt_plot_radio = W.QRadioButton("Real time")
        self.yes_ate_plot_radio = W.QRadioButton("At the end")
        self.no_plot_radio = W.QRadioButton("No")
        self.yes_rt_plot_radio.setChecked(True)
        plot_group = W.QButtonGroup(self)
        for rb in (self.yes_rt_plot_radio, self.yes_ate_plot_radio, self.no_plot_radio):
            plot_group.addButton(rb)
            plot_row.addWidget(rb)
        form.addRow("Plot:", plot_row)

        # Save radios + path
        save_row = W.QHBoxLayout()
        self.yes_save_radio = W.QRadioButton("Yes")
        self.no_save_radio = W.QRadioButton("No")
        self.yes_save_radio.setChecked(True)
        save_group = W.QButtonGroup(self)
        save_group.addButton(self.yes_save_radio)
        save_group.addButton(self.no_save_radio)
        save_row.addWidget(self.yes_save_radio)
        save_row.addWidget(self.no_save_radio)
        form.addRow("Save Data:", save_row)

        self.path_line_edit = W.QLineEdit(get_default_desktop_path())
        form.addRow("Save Folder:", self.path_line_edit)
        root.addLayout(form)
        root.addStretch(1)

        self._connect_change_signals()
        self.refresh_tags()

    def _build_operation_fields(self, form: W.QFormLayout) -> None:
        if self.op_key in ("send", "step", "model"):
            self.step_range_min_in = W.QDoubleSpinBox()
            self.step_range_min_in.setRange(-1e6, 1e6)
            self.step_range_min_in.setValue(0.0)
            self.step_range_max_in = W.QDoubleSpinBox()
            self.step_range_max_in.setRange(-1e6, 1e6)
            self.step_range_max_in.setValue(50.0)
            form.addRow("Output Min (Eng):", self.step_range_min_in)
            form.addRow("Output Max (Eng):", self.step_range_max_in)

        if self.op_key == "step":
            self.step_on_s_in = W.QDoubleSpinBox()
            self.step_on_s_in.setRange(0.0, 3600.0)
            self.step_on_s_in.setDecimals(2)
            self.step_on_s_in.setValue(2.0)
            self.step_on_s_in.setSuffix(" s")
            form.addRow("Step Time:", self.step_on_s_in)

        if self.op_key == "model":
            self.degree_spin = W.QSpinBox()
            self.degree_spin.setRange(1, 3)
            self.degree_spin.setValue(1)
            self.out_lag_spin = W.QSpinBox()
            self.out_lag_spin.setRange(1, 10)
            self.out_lag_spin.setValue(2)
            self.inp_lag_spin = W.QSpinBox()
            self.inp_lag_spin.setRange(1, 10)
            self.inp_lag_spin.setValue(2)
            form.addRow("Polynomial Degree:", self.degree_spin)
            form.addRow("Output Lag (ny):", self.out_lag_spin)
            form.addRow("Input Lag (nu):", self.inp_lag_spin)

        if self.op_key == "pid":
            self.setpoint_spin = W.QDoubleSpinBox()
            self.setpoint_spin.setRange(-1e6, 1e6)
            self.setpoint_spin.setValue(30.0)
            self.kp_spin = W.QDoubleSpinBox()
            self.kp_spin.setRange(-1e6, 1e6)
            self.kp_spin.setValue(1.0)
            self.ki_spin = W.QDoubleSpinBox()
            self.ki_spin.setRange(-1e6, 1e6)
            self.ki_spin.setValue(0.2)
            self.kd_spin = W.QDoubleSpinBox()
            self.kd_spin.setRange(-1e6, 1e6)
            self.kd_spin.setValue(0.0)
            form.addRow("Setpoint (Eng):", self.setpoint_spin)
            form.addRow("Kp:", self.kp_spin)
            form.addRow("Ki:", self.ki_spin)
            form.addRow("Kd:", self.kd_spin)

        if self.op_key == "lqr":
            self.lqr_ref_spin = W.QDoubleSpinBox()
            self.lqr_ref_spin.setRange(-1e6, 1e6)
            self.lqr_ref_spin.setValue(20.0)
            form.addRow("State Reference (Eng):", self.lqr_ref_spin)

        if self.op_key == "ddc":
            self.ddc_setpoint_spin = W.QDoubleSpinBox()
            self.ddc_setpoint_spin.setRange(-1e6, 1e6)
            self.ddc_setpoint_spin.setValue(25.0)
            form.addRow("DDC Setpoint (Eng):", self.ddc_setpoint_spin)

    def _connect_change_signals(self) -> None:
        for w in self.findChildren(W.QAbstractSpinBox):
            w.valueChanged.connect(lambda *_: self.changed.emit())
        for w in self.findChildren(W.QAbstractButton):
            w.toggled.connect(lambda *_: self.changed.emit())
        for w in self.findChildren(W.QLineEdit):
            w.textChanged.connect(lambda *_: self.changed.emit())

    def refresh_tags(self) -> None:
        self.engineering_unit = self.state.primary_unit
        ins = ", ".join(f"{t.name} [{t.unit or 'eng'}]" for t in self.state.input_tags) or "None"
        outs = (
            ", ".join(
                f"{t.name} [{t.min_eng}..{t.max_eng} {t.unit or 'eng'}, {t.safe_stop.mode.value}]"
                for t in self.state.output_tags
            )
            or "None"
        )
        self.tags_summary_label.setText(f"Inputs (PV): {ins}\nOutputs (MV): {outs}")

    def open_safety_dialog(self) -> None:
        dlg = SafetyPolicyDialog(self.state, parent=self)
        if dlg.exec() == W.QDialog.Accepted:
            self.refresh_tags()
            self.changed.emit()

    def _plot_mode(self) -> str:
        if self.yes_rt_plot_radio.isChecked():
            return "realtime"
        if self.yes_ate_plot_radio.isChecked():
            return "end"
        return "no"

    def run_operation(self) -> Any:
        """Execute the configured operation against ``self.state.backend``."""
        backend = self.state.backend
        if backend is None or not self.state.is_connected:
            raise RuntimeError(f"[PYDAQ] {self.state.protocol.upper()} backend is not connected.")

        ts = float(self.Ts_in.value())
        duration = float(self.sesh_dur_in.value())
        save = self.yes_save_radio.isChecked()
        plot_mode = self._plot_mode()
        path = self.path_line_edit.text().strip() or None
        interlock = (
            InterlockChecker(self.state.interlock_tag)
            if self.state.interlock_tag is not None
            else None
        )

        if self.op_key == "get":
            from pydaq.data_acquisition import DataAcquisition

            obj = DataAcquisition(
                ts=ts,
                session_duration=duration,
                plot_mode=plot_mode,
                save=save,
            )
            if path:
                obj.path = path
            obj.data_acquisition_backend(backend, list(self.state.input_tags), interlock=interlock)
            self.window.fetched_object = obj
            return obj

        if self.op_key == "send":
            from pydaq.signal_generation import SignalGeneration

            n_pts = max(2, int(round(duration / ts)))
            wave = np.linspace(
                self.step_range_min_in.value(), self.step_range_max_in.value(), n_pts
            )
            obj = SignalGeneration(
                data=wave,
                ts=ts,
                ao_min=float(self.step_range_min_in.value()),
                ao_max=float(self.step_range_max_in.value()),
                plot_mode=plot_mode,
                save=save,
            )
            if path:
                obj.path = path
            obj.signal_generation_backend(
                backend, list(self.state.output_tags), interlock=interlock
            )
            self.window.fetched_object = obj
            return obj

        if self.op_key == "step":
            from pydaq.open_loop_experiment import OpenLoopExperiment

            obj = OpenLoopExperiment(
                ts=ts,
                session_duration=duration,
                step_time=float(self.step_on_s_in.value()),
                step_min=float(self.step_range_min_in.value()),
                step_max=float(self.step_range_max_in.value()),
                plot_mode=plot_mode,
                save=save,
            )
            if path:
                obj.path = path
            obj.open_loop_experiment_backend(
                backend,
                list(self.state.input_tags),
                list(self.state.output_tags),
                interlock=interlock,
            )
            self.window.fetched_object = obj
            return obj

        if self.op_key == "model":
            from pydaq.system_identification import SystemIdentification

            obj = SystemIdentification(
                ts=ts,
                session_duration=duration,
                ao_min=float(self.step_range_min_in.value()),
                ao_max=float(self.step_range_max_in.value()),
                degree=int(self.degree_spin.value()),
                out_lag=int(self.out_lag_spin.value()),
                inp_lag=int(self.inp_lag_spin.value()),
                plot_mode=plot_mode,
                save=save,
            )
            if path:
                obj.path = path
            obj.system_identification_backend(
                backend,
                list(self.state.input_tags),
                list(self.state.output_tags),
                interlock=interlock,
            )
            self.window.fetched_object = obj
            return obj

        if self.op_key == "pid":
            from pydaq.pid_control import PIDControl

            obj = PIDControl(
                Kp=float(self.kp_spin.value()),
                Ki=float(self.ki_spin.value()),
                Kd=float(self.kd_spin.value()),
                setpoint=float(self.setpoint_spin.value()),
                period=ts,
            )
            obj.pid_control_backend(
                backend,
                self.state.input_tags[0],
                self.state.output_tags[0],
                interlock=interlock,
            )
            try:
                for _ in range(max(1, int(round(duration / ts)))):
                    obj.update_plot_backend()
            finally:
                obj.close_backend()
            self.window.fetched_object = obj
            return obj

        if self.op_key == "lqr":
            from pydaq.lqr_control import LQRControl

            n_in = len(self.state.input_tags)
            n_out = len(self.state.output_tags)
            obj = LQRControl(
                ts=ts,
                session_duration=duration,
                plot_mode=plot_mode,
                save=save,
            )
            obj.A = np.eye(n_in) * 0.9
            obj.B = np.ones((n_in, n_out)) * 0.1
            obj.C = np.eye(n_in)
            obj.D = np.zeros((n_in, n_out))
            obj.Q = np.eye(n_in)
            obj.R = np.eye(n_out)
            if path:
                obj.path = path
            obj.lqr_control_backend(
                backend,
                list(self.state.input_tags),
                list(self.state.output_tags),
                x_eq=np.full((n_in, 1), float(self.lqr_ref_spin.value())),
                interlock=interlock,
            )
            self.window.fetched_object = obj
            return obj

        from pydaq.data_driven_control import DataDrivenControl, create_default_ncbt_basis

        obj = DataDrivenControl(
            rho=[0.6, -0.2],
            beta=create_default_ncbt_basis()[:2],
            setpoint=float(self.ddc_setpoint_spin.value()),
            period=ts,
        )
        obj.data_driven_control_backend(
            backend,
            self.state.input_tags[0],
            self.state.output_tags[0],
            interlock=interlock,
        )
        try:
            for _ in range(max(1, int(round(duration / ts)))):
                obj.update_plot_backend()
        finally:
            obj.close_backend()
        self.window.fetched_object = obj
        return obj


class IndustrialBenchmarkDialog(W.QDialog):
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

        self.run_btn.clicked.connect(self.run_benchmark)

    def run_benchmark(self) -> dict[str, Any]:
        if not self.state.is_connected or not self.state.input_tags:
            self.results_label.setText("Connect and map at least one input (PV) tag first.")
            return {}
        period_s = float(self.ts_spin.value())
        duration_s = max(period_s * int(self.n_samples_spin.value()), period_s * 5.0)
        res = benchmark_industrial(
            self.state.backend,
            self.state.input_tags,
            self.state.output_tags,
            duration_s=duration_s,
            period_s=period_s,
        )
        macro = (
            f"{res['estimated_macrocycle_s'] * 1000:.1f} ms"
            if res.get("estimated_macrocycle_s") is not None
            else "N/A"
        )
        rtt = res["read_rtt_ms"]
        self.state.last_rtt_ms = float(rtt["p50"])
        self.results_label.setText(
            f"Protocol: {res['protocol'].upper()} ({res['endpoint']})\n"
            f"Samples: {res['samples']} | Stale ratio: {res['stale_ratio'] * 100:.1f}%\n"
            f"Read RTT p50 / p99 / max: {rtt['p50']:.2f} / {rtt['p99']:.2f} / "
            f"{rtt['max']:.2f} ms\n"
            f"Detected macrocycle: {macro}\n"
            f"Recommended min Ts: {res['recommended_min_ts_s']:.3f} s"
        )
        return res
