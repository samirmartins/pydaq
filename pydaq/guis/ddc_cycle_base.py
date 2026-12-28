"""Shared discrete-plant simulation and Qt dialog helpers for Data-Driven Control cycles."""

import numpy as np
from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QDialog
from scipy import signal as scipy_signal

from .presentation import save_ddc_recording
from .realtime_plot import RealtimePlotWidget


def make_discrete_plant_simulator(numerator, denominator):
    """Build a discrete-time q^-1 filter state ``[b, a, zi]`` for DDC simulation."""
    b = np.asarray(numerator, dtype=float).reshape(-1)
    a = np.asarray(denominator, dtype=float).reshape(-1)
    if not np.all(np.isfinite(b)) or not np.all(np.isfinite(a)):
        raise ValueError("Simulated plant coefficients must be finite numbers.")
    b = np.trim_zeros(b, "b")
    a = np.trim_zeros(a, "b")
    if b.size == 0 or np.all(b == 0) or a.size == 0 or a[0] == 0:
        raise ValueError(
            "Invalid simulated plant: numerator and denominator must be non-zero q^-1 coefficient vectors."
        )
    a0 = a[0]
    a = a / a0
    b = b / a0
    poles = np.roots(a) if len(a) > 1 else np.array([])
    if poles.size and np.any(np.abs(poles) >= 1.0):
        raise ValueError(
            "The selected discrete-time simulated plant is unstable (a pole is on or outside the unit circle). Check the denominator coefficients."
        )
    return [b, a, np.zeros(max(len(a), len(b)) - 1, dtype=float)]


def sim_plant_output(u, state):
    """Output the next sample reads while ``u`` is held, without advancing the plant."""
    b, _a, zi = state
    return float(b[0] * u + (zi[0] if zi.size else 0.0))


def sim_plant_step(u, state):
    """Advance the discrete-time simulated plant by one sample and return the output."""
    b, a, zi = state
    y, zf = scipy_signal.lfilter(b, a, [float(u)], zi=zi)
    state[2][:] = zf
    value = float(y[0])
    if not np.isfinite(value):
        raise FloatingPointError("The simulated plant produced a non-finite output.")
    return value


class _BaseDDCCycleDialog(QDialog):
    """Common plot, thread lifecycle, and recording helpers shared by Arduino and NI-DAQ DDC dialogs."""

    def _build_ddc_plots(self, *, pwm_axis: bool) -> None:
        self.plot_prbs = RealtimePlotWidget(parent=self)
        self.plot_prbs.add_panel("prbs", ylabel="Voltage (V)", xlabel="Time (s)")
        if pwm_axis:
            self.plot_prbs.add_pwm_axis("prbs")
        self.plot_prbs.add_curve("prbs", "u", label="Input u", color="#33aaff", step_mode=True)
        self.plot_prbs.add_curve("prbs", "y", label="Output y", color="#ff5555")
        self.prbs_plot_layout.addWidget(self.plot_prbs)

        self.plot_ctl = RealtimePlotWidget(parent=self)
        self.plot_ctl.add_panel("y", ylabel="Voltage (V)")
        if pwm_axis:
            self.plot_ctl.add_panel(
                "u",
                ylabel="Control u (V)",
                xlabel="Time (s)",
                secondary_ylabel="PWM",
                secondary_scale=51.0,
                link_x_to="y",
            )
        else:
            self.plot_ctl.add_panel("u", ylabel="Control u (V)", xlabel="Time (s)", link_x_to="y")
        self.plot_ctl.add_curve("y", "r", label="Reference", color="#66ff66", dashed=True)
        self.plot_ctl.add_curve("y", "y", label="Measurement", color="#ff5555")
        self.plot_ctl.add_curve("u", "u", label="Control u", color="#33aaff", step_mode=True)
        self.control_plot_layout.addWidget(self.plot_ctl)

    def _wire_worker_thread(
        self,
        worker,
        *,
        on_state,
        on_collection,
        on_control,
        on_designed,
        on_error,
        on_finished,
        collection_signal,
        control_signal,
    ) -> None:
        self.worker = worker
        self.prbs_buffer = worker.prbs_buffer
        self.control_buffer = worker.control_buffer
        self._dirty = True
        self.thread = QThread(self)
        worker.moveToThread(self.thread)
        self.thread.started.connect(worker.run)
        worker.state.connect(on_state)
        worker.status.connect(self.label_status.setText)
        worker.progress.connect(self.progressBar.setValue)
        collection_signal.connect(on_collection)
        control_signal.connect(on_control)
        worker.designed.connect(on_designed)
        worker.error.connect(on_error)
        worker.finished.connect(on_finished)
        worker.finished.connect(self.thread.quit)
        self.thread.finished.connect(worker.deleteLater)
        self.thread.finished.connect(self._thread_finished)
        self.thread.finished.connect(self.thread.deleteLater)
        self.button_start.setEnabled(False)
        self.button_stop.setEnabled(True)
        self.button_refresh.setEnabled(False)
        self.thread.start()

    def _show_rho_estimate(self, rho, samples, elapsed, *, separator=None) -> None:
        kwargs = {"precision": 10, "max_line_width": 10000}
        if separator is not None:
            kwargs["separator"] = separator
        self.edit_rho.setPlainText(np.array2string(rho, **kwargs))
        self.label_samples_used.setText(str(samples))
        self.label_estimation_time.setText(f"{elapsed:.5f} s")
        self.label_design_status.setText("Valid")

    def _draw_cycle_plots(self) -> None:
        if not self._dirty:
            return
        self._dirty = False
        tc, prbs = self.prbs_buffer.snapshot()
        for name in ("u", "y"):
            self.plot_prbs.update_curve(name, tc, prbs[name])
        tt, ctl = self.control_buffer.snapshot()
        for name in ("r", "y", "u"):
            self.plot_ctl.update_curve(name, tt, ctl[name])

    def _on_cycle_thread_finished(self) -> None:
        self.thread.wait()  # finished is emitted before the thread deletes the worker
        self.worker = None
        self.thread = None
        self.button_start.setEnabled(not self._close_requested)
        self.button_refresh.setEnabled(True)
        if self._close_requested:
            QTimer.singleShot(0, self.close)

    def _save_ddc_result(self, path, result):
        return save_ddc_recording(path, result, self.edit_beta.toPlainText())
