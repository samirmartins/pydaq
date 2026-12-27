"""Shared validation, error handling, and reference-dialog helpers for LQR GUI widgets."""

import warnings

import numpy as np

from .gui_helpers import show_error, with_details


def build_lqr_controller(widget, lqr_cls):
    """Instantiate and configure an ``LQRControl`` from common Arduino/NI-DAQ widget fields."""
    controller = lqr_cls()

    if widget.A is None or widget.B is None or widget.Q is None or widget.R is None:
        raise ValueError(
            "[PYDAQ] Missing configuration: Matrices are not defined. Cannot simulate or run control."
        )

    if widget.yes_save_radio.isChecked() and widget.path_line_edit.text() == "":
        raise ValueError("[PYDAQ] Missing configuration: Empty save path.")

    controller.path = widget.path_line_edit.text()
    controller.A, controller.B, controller.C, controller.D = widget.A, widget.B, widget.C, widget.D
    controller.Q, controller.R = widget.Q, widget.R

    controller.plot_prefs = {
        "y": widget.chk_plot_y.isChecked(),
        "x": widget.chk_plot_x.isChecked(),
        "e": widget.chk_plot_e.isChecked(),
        "u": widget.chk_plot_u.isChecked(),
    }

    if widget.yes_rt_plot_radio.isChecked() or widget.yes_ate_plot_radio.isChecked():
        if not any(controller.plot_prefs.values()):
            raise ValueError(
                "[PYDAQ] Missing configuration: Please select at least one axis (y, x, e, or u) to plot."
            )

    if widget.yes_reference_radio.isChecked():
        if widget.X_ref is None or widget.U_eq is None:
            raise ValueError(
                "[PYDAQ] Missing configuration: Reference Tracking is enabled but X_ref or U_eq are empty."
            )

        if widget.is_trajectory:
            expected_duration = widget.trajectory_steps * widget.Ts_in.value()
            if abs(widget.sesh_dur_in.value() - expected_duration) > 1e-3:
                raise ValueError(
                    f"[PYDAQ] Trajectory File Mismatch: Session duration must be exactly {expected_duration:.2f}s "
                    f"({widget.trajectory_steps} rows * {widget.Ts_in.value()}s) to match the uploaded trajectory file."
                )

        controller.use_reference = True
        controller.x_ref = widget.X_ref
        controller.u_eq = widget.U_eq
    else:
        controller.use_reference = False

    controller.ts = widget.Ts_in.value()
    controller.session_duration = widget.sesh_dur_in.value()
    controller.save = widget.save_radio_group.checkedId() == -2

    if widget.yes_rt_plot_radio.isChecked():
        controller.plot_mode = "realtime"
    elif widget.yes_ate_plot_radio.isChecked():
        controller.plot_mode = "end"
    else:
        controller.plot_mode = "no"

    return controller


def validate_lqr_dimensions(widget, n_states, n_inputs, *, hardware_labels=True):
    """Validate shapes of A, B, and optional X_ref/U_eq against state/input counts."""
    A_arr = np.array(widget.A)
    B_arr = np.array(widget.B)

    if A_arr.ndim != 2 or A_arr.shape[0] != A_arr.shape[1] or A_arr.shape[0] != n_states:
        suffix = "AI channels" if hardware_labels else "system states"
        raise ValueError(
            f"[PYDAQ] Dimension mismatch: Matrix A must be {n_states}x{n_states} to match {suffix}!"
        )

    if B_arr.ndim != 2 or B_arr.shape[0] != n_states or B_arr.shape[1] != n_inputs:
        suffix = "AI and AO channels" if hardware_labels else "system inputs"
        raise ValueError(
            f"[PYDAQ] Dimension mismatch: Matrix B must be {n_states}x{n_inputs} to match {suffix}!"
        )

    if widget.yes_reference_radio.isChecked():
        X_arr = np.array(widget.X_ref, ndmin=2)
        U_arr = np.array(widget.U_eq, ndmin=2)

        if X_arr.shape[1] != n_states:
            raise ValueError(
                f"[PYDAQ] Dimension mismatch: Reference X_ref must have {n_states} columns (states) to match Matrix A / AI channels!"
            )

        if U_arr.shape[1] != n_inputs:
            raise ValueError(
                f"[PYDAQ] Dimension mismatch: Reference U_eq must have {n_inputs} columns (inputs) to match Matrix B / AO channels!"
            )


def handle_lqr_start_error(exc, error_window_cls, *, include_firmware=False):
    """Emit a warning and display the standardized LQR configuration error dialog."""
    err_msg = str(exc)
    if err_msg:
        warnings.warn(err_msg, stacklevel=2)

    error_w = error_window_cls()

    if "Dimension mismatch" in err_msg:
        error_w.ui.confirm.setText("Dimension mismatch: Number of selected channels incorrect.")
    elif include_firmware and "Firmware" in err_msg:
        error_w.ui.confirm.setText(
            "Firmware not detected or outdated. Open Tools > Hardware Setup to upload the firmware."
        )
    elif "Matrices are not defined" in err_msg:
        error_w.ui.confirm.setText(
            "Missing configuration: LQR Matrices (A, B, Q, R) must be defined before running."
        )
    elif "Trajectory File Mismatch" in err_msg:
        error_w.ui.confirm.setText(
            "Trajectory File Mismatch: Session duration must match the uploaded trajectory file."
        )
    else:
        error_w.ui.confirm.setText(
            with_details(
                "Missing configuration: Please ensure device, channels, and save path are properly defined.",
                exc,
            )
        )

    error_w.exec()


def handle_lqr_reference_toggle(widget, checked):
    """Guard reference tracking toggle until matrices A and B are defined."""
    if checked:
        if widget.A is None or widget.B is None:
            widget.no_reference_radio.blockSignals(True)
            widget.no_reference_radio.setChecked(True)
            widget.no_reference_radio.blockSignals(False)
            show_error("Please define the LQR Matrices (A, B) first before setting references.")
            return
        widget.openReferenceWindow()


def open_lqr_reference_window(widget, ref_widget_cls):
    """Open the LQR reference editor pre-populated with cached X_ref and U_eq values."""
    widget.RefWindow = ref_widget_cls(n_states=widget.n_states, n_inputs=widget.n_inputs)
    if widget.X_ref is not None and widget.U_eq is not None:
        for key, value in {"X": widget.X_ref, "U": widget.U_eq}.items():
            if value is not None:
                widget.RefWindow.default_matrices[key] = value
        widget.RefWindow.update_sizes()
    widget.RefWindow.dataEntered.connect(widget.update_reference_values)
    widget.RefWindow.show()
