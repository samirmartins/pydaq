"""Small shared helpers eliminating identical boilerplate across Arduino and NI-DAQ GUI widgets."""

import warnings

import numpy as np

from .gui_helpers import identification_model_arguments, offer_ni_inputs, show_error, with_details


def read_plot_mode(widget) -> str:
    """Return ``'realtime'``, ``'end'``, or ``'no'`` from standard PYDAQ plot radio buttons."""
    if widget.yes_rt_plot_radio.isChecked():
        return "realtime"
    if widget.yes_ate_plot_radio.isChecked():
        return "end"
    return "no"


def validate_save_path(widget) -> str:
    """Ensure a non-empty save path when saving is enabled, and return the path text."""
    yes_save = getattr(widget, "yes_save_radio", None)
    if yes_save is not None and yes_save.isChecked() and widget.path_line_edit.text() == "":
        raise ValueError("[PYDAQ] Missing configuration: Empty save path.")
    return widget.path_line_edit.text()


def verify_arduino_firmware(target, *, timed: bool = True, close_after: bool = False) -> None:
    """Fail-fast check that the connected Arduino runs the unified PYDAQ firmware."""
    try:
        target._open_serial()
        verifier = target._verify_timed_firmware if timed else target._verify_arduino_firmware
        firmware_ok = verifier()
        if not firmware_ok or close_after:
            if hasattr(target, "_close_serial"):
                target._close_serial()
            elif hasattr(target, "ser") and target.ser.is_open:
                target.ser.close()
    except Exception:
        firmware_ok = False
        if hasattr(target, "_close_serial"):
            target._close_serial()
        elif hasattr(target, "ser") and target.ser.is_open:
            target.ser.close()

    if not firmware_ok:
        raise ValueError(
            "[PYDAQ] PyDAQ Firmware not detected on this board! Open Tools > Hardware Setup to upload the firmware."
        )


def show_widget_start_error(
    exc, error_window_cls, *, include_dimension: bool = True, include_firmware: bool = False
) -> None:
    """Warn and display the standardized configuration error dialog for experiment widgets."""
    err_msg = str(exc)
    if err_msg:
        warnings.warn(err_msg, stacklevel=2)

    error_w = error_window_cls()
    if include_dimension and "Dimension mismatch" in err_msg:
        error_w.ui.confirm.setText("Dimension mismatch: Number of selected channels incorrect.")
    elif include_firmware and "Firmware" in err_msg:
        error_w.ui.confirm.setText(
            "Firmware not detected or outdated. Open Tools > Hardware Setup to upload the firmware."
        )
    else:
        error_w.ui.confirm.setText(
            with_details(
                "Missing configuration: Please ensure device, channels, and save path are properly defined.",
                exc,
            )
        )
    error_w.exec()


def refresh_nidaq_single_channels(widget, nidaq_available: bool, nidaqmx_mod) -> None:
    """Refresh single-channel AI and AO combo boxes for the currently selected NI-DAQ device."""
    try:
        dev_name = widget.device_names[widget.device_type.index(widget.device_combo.currentText())]
        if nidaq_available:
            dev = nidaqmx_mod.system.device.Device(dev_name)
            new_ao = dev.ao_physical_chans.channel_names
            new_ai = dev.ai_physical_chans.channel_names
        else:
            new_ao = []
            new_ai = []
    except Exception:
        new_ao = []
        new_ai = []

    widget.available_ao_channels = new_ao
    widget.available_ai_channels = new_ai

    widget.ao_channel_combo.clear()
    widget.ai_channel_combo.clear()
    widget.ao_channel_combo.addItems(widget.available_ao_channels)
    widget.ai_channel_combo.addItems(widget.available_ai_channels)

    if widget.available_ao_channels:
        widget.ao_channel_combo.setCurrentIndex(0)
    if widget.available_ai_channels:
        widget.ai_channel_combo.setCurrentIndex(0)
    offer_ni_inputs(widget)


def launch_pid_dialog(widget, dialog_cls, *, board: str, hardware_id, terminal) -> None:
    """Read common PID form fields, open ``dialog_cls``, and emit the resulting controller."""
    widget.kp = widget.doubleSpinBox_kp.value() if widget.doubleSpinBox_kp.isEnabled() else None
    widget.ki = widget.doubleSpinBox_ki.value() if widget.doubleSpinBox_ki.isEnabled() else None
    widget.kd = widget.doubleSpinBox_kd.value() if widget.doubleSpinBox_kd.isEnabled() else None
    widget.numerator = widget.lineEdit_numerator.text()
    widget.denominator = widget.lineEdit_denominator.text()
    widget.index = widget.comboBox_type.currentIndex()
    widget.setpoint = widget.doubleSpinBox_setpoint.value()
    if board == "industrial":
        pv = next(t for t in widget._industrial_state.input_tags if t.name == widget.channels[0])
        widget.unit = pv.display_label()
        widget.equationvu = widget.equationuv = ""
    else:
        widget.getunit()
        widget.equationvu = widget.lineEdit_equationvu.text()
        widget.equationuv = widget.lineEdit_equationuv.text()
    widget.period = widget.doubleSpinBox_period.value()
    widget.save = widget.save_radio_group.checkedId() == -2
    widget.board = board

    print("\n[PYDAQ] Opening PID Control Dialog ...")
    plot_window = dialog_cls()
    plot_window.check_board(
        widget.board, hardware_id, widget.ao_channels, widget.channels, terminal, widget.simulate
    )
    if (
        plot_window.set_parameters(
            widget.kp,
            widget.ki,
            widget.kd,
            widget.index,
            widget.numerator,
            widget.denominator,
            widget.setpoint,
            widget.unit,
            widget.equationvu,
            widget.equationuv,
            widget.period,
            widget.path,
            widget.save,
        )
        is False
    ):
        return
    plot_window.send_values.connect(widget.update_values)
    plot_window.exec()
    if plot_window.pid is not None and not plot_window.control_error:
        widget.signals.returned.emit(plot_window.pid)


def populate_sysid_common(widget, model) -> None:
    """Copy shared timing, plot, save, and PRBS settings onto a ``SystemIdentification`` instance."""
    model.ts = widget.Ts_in.value()
    model.start_save_time = widget.save_time_in.value()
    model.session_duration = widget.sesh_dur_in.value()
    model.plot_mode = read_plot_mode(widget)
    model.save = widget.save_radio_group.checkedId() == -2
    model.prbs_bits = widget.signal_bits
    model.ao_min, model.ao_max = widget.prbs_low, widget.prbs_high
    model.prbs_seed = widget.signal_seed
    model.var_tb = widget.signal_var_tb
    model.data = []
    model.time_var = []
    model.out_read = []
    model.error_path = False


def run_sysid_session(widget, model, board: str, run_batch_fn, *, close_serial: bool = False):
    """Run live or batch system identification and emit the fitted model on success."""
    try:
        mode = getattr(widget, "identification_mode", None)
        if mode is not None and mode.currentData() == "live":
            from .live_identification import run_live_identification

            run_live_identification(
                model, board, identification_model_arguments(widget), widget.window()
            )
        else:
            run_batch_fn()
    except (ValueError, OSError) as exc:
        show_error(with_details("System Identification could not start.", exc))
        return
    finally:
        if close_serial:
            model._close_serial()
    if model.identification_error:
        show_error(f"The model could not be identified: {model.identification_error}.")
    else:
        widget.signals.returned.emit(model)


def prepare_signal_matrix(
    path, selected_channels, *, low: float, high: float, unit_suffix: str = ""
):
    """Load a 1D or 2D ``.dat`` waveform matrix and validate channel count and voltage range."""
    raw_data = np.loadtxt(path, dtype=float)
    n_channels = len(selected_channels)

    if raw_data.ndim == 1:
        data_matrix = np.tile(raw_data.reshape(-1, 1), (1, n_channels))
    elif raw_data.ndim == 2:
        if raw_data.shape[1] != n_channels:
            raise ValueError(
                f"[PYDAQ] Dimension mismatch: Number of selected channels incorrect. "
                f"File has {raw_data.shape[1]} columns, but {n_channels} channels were selected."
            )
        data_matrix = raw_data
    else:
        raise ValueError("[PYDAQ] Missing configuration: Unsupported file format.")

    if np.any(data_matrix < low) or np.any(data_matrix > high):
        raise ValueError(f"Data out of range [{low}, {high}]{unit_suffix}")

    return data_matrix


def load_open_loop_stimulus_file(path: str, low: float, high: float, *, unit: str = "V"):
    """Load and validate a 1D stimulus waveform file for open-loop experiments."""
    stim_path = path.strip()
    if not stim_path:
        raise ValueError("[PYDAQ] Missing configuration: Select a stimulus file.")
    raw = np.loadtxt(stim_path, dtype=float)
    if raw.ndim == 2 and raw.shape[1] == 1:
        raw = raw.ravel()
    if raw.ndim != 1 or raw.size < 2:
        raise ValueError(
            "[PYDAQ] Stimulus file must contain a 1D waveform with at least 2 samples."
        )
    if raw.min() < low or raw.max() > high:
        raise ValueError(f"Data out of range [{low:g}, {high:g}] {unit}")
    return raw
