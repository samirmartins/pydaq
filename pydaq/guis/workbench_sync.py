"""Per-operation validation and session-summary helpers extracted from ``Workbench.sync``."""

import os
from html import escape
from pathlib import Path

import numpy as np

from pydaq.utils.base import get_default_desktop_path


def validate_ddc_coefficients(form, simulation: bool, error: str) -> str:
    """Validate DDC coefficient tables and update the inline review link on failure."""
    form.ddc_issue.hide()
    groups = form.ddc_coefficient_groups if simulation else form.ddc_coefficient_groups[:3]
    for toggle, table, read in groups:
        try:
            read()
        except ValueError as exc:
            error = f"Check the coefficient table. {exc}"
            form.ddc_review_target = toggle, table
            form.ddc_issue.setText(
                f'Check coefficients in <a href="coefficients">{escape(toggle.text())}</a>.'
            )
            form.ddc_issue.show()
            break
    return error


def validate_lqr_selection(form, simulation: bool, error: str) -> str:
    """Validate that LQR matrices exist and match the selected AI/AO channel counts."""
    if form.A is None:
        return "Define the system and LQR matrices."
    if not simulation and not error:
        n, m = np.shape(form.A)[0], np.shape(form.B)[1]
        if (len(form.get_selected_ai()), len(form.get_selected_ao())) != (n, m):
            return (
                f"The LQR matrices have {n} states and {m} inputs: select {n} analog "
                f"input{'s' if n > 1 else ''} and {m} output{'s' if m > 1 else ''}."
            )
    return error


def _sync_open_loop_visibility(workbench, form, *, is_step: bool, is_file: bool, is_arduino: bool):
    if hasattr(form, "step_time_label"):
        form.step_time_label.setVisible(is_step)
        form.step_on_s_in.setVisible(is_step)
        form.pid_label.setVisible(is_step)
        form.yes_pid_radio.setVisible(is_step)
        form.no_pid_radio.setVisible(is_step)
        form.PID_comboBox.setVisible(is_step)
        form.step_preview_label.setVisible(is_step)
        form.open_loop_preview.setVisible(not is_step)
        form.sesh_dur_in.setEnabled(not is_file)
    if hasattr(form, "stimulus_file_edit"):
        form.stimulus_file_edit.setVisible(is_file)
        form.stimulus_file_browse.setVisible(is_file)
        form.signal_summary_label.setVisible(not is_step and not is_file)
        form.signal_config_button.setVisible(not is_step and not is_file)
    if is_arduino and getattr(form, "_last_open_loop_pwm", None) != (not is_step):
        from .gui_helpers import apply_arduino_board_pins

        form._last_open_loop_pwm = not is_step
        apply_arduino_board_pins(form, workbench._applied_arduino_board)


def _load_open_loop_preview_file(form, *, is_arduino: bool, read_signal_file):
    stim_sig, stim_problem = read_signal_file(form.stimulus_file_edit.text())
    if stim_sig is None:
        return stim_sig, stim_problem
    if stim_sig.ndim == 2 and stim_sig.shape[1] == 1:
        stim_sig = stim_sig.ravel()
    if stim_sig.ndim != 1 or stim_sig.size < 2:
        return (
            stim_sig,
            "Stimulus file must contain a single-column waveform with at least 2 samples.",
        )
    if is_arduino and (stim_sig.min() < 0.0 or stim_sig.max() > 5.0):
        return (
            stim_sig,
            f"Signal values from {stim_sig.min():.3g} to {stim_sig.max():.3g} V "
            "are outside the Arduino 0–5 V range.",
        )
    if not is_arduino:
        low_v, high_v = sorted((form.step_range_min_in.value(), form.step_range_max_in.value()))
        if stim_sig.min() < low_v or stim_sig.max() > high_v:
            unit = getattr(form, "engineering_unit", "V") or "V"
            return (
                stim_sig,
                f"Signal values from {stim_sig.min():.3g} to {stim_sig.max():.3g} {unit} "
                "are outside the output range.",
            )
    return stim_sig, stim_problem


def sync_open_loop_form(
    workbench, form, error: str, *, read_signal_file, update_signal_preview
) -> str:
    """Synchronize open-loop experiment controls, stimulus preview, and validation."""
    source_kind = (
        form.signal_source_combo.currentData() if hasattr(form, "signal_source_combo") else "step"
    )
    is_step = source_kind == "step"
    is_file = source_kind == "file"
    is_arduino = not hasattr(form, "step_range_min_in")
    _sync_open_loop_visibility(
        workbench, form, is_step=is_step, is_file=is_file, is_arduino=is_arduino
    )
    if is_step:
        if not error:
            if form.step_on_s_in.value() >= form.sesh_dur_in.value():
                return "Step time must be shorter than the session duration."
            if (
                hasattr(form, "step_range_min_in")
                and form.step_range_min_in.value() == form.step_range_max_in.value()
            ):
                levels = "voltages" if getattr(form, "engineering_unit", "V") == "V" else "levels"
                return f"Initial and final {levels} are equal, so there is no step."
        return error

    if is_file:
        stim_sig, stim_problem = _load_open_loop_preview_file(
            form, is_arduino=is_arduino, read_signal_file=read_signal_file
        )
        stim_label = "Stimulus file"
    else:
        from .signal_generation_sources import SIGNAL_SOURCE_LABELS, generate_source_waveform

        stim_label = SIGNAL_SOURCE_LABELS.get(source_kind, "Stimulus")
        if is_arduino:
            bounds = (0.0, 5.0)
        else:
            low_v, high_v = sorted((form.step_range_min_in.value(), form.step_range_max_in.value()))
            bounds = (low_v, high_v) if low_v < high_v else (0.0, 5.0)
        try:
            stim_sig, stim_summary = generate_source_waveform(
                source_kind,
                form.Ts_in.value(),
                form.sesh_dur_in.value(),
                bounds,
                params=form.signal_source_settings.get(source_kind),
                arduino=is_arduino,
                unit=getattr(form, "engineering_unit", "V") or "V",
            )
            stim_problem = None
            form.signal_summary_label.setText(stim_summary)
        except ValueError as exc:
            stim_sig, stim_problem = None, str(exc)
            form.signal_summary_label.setText(stim_problem)

    update_signal_preview(
        form.open_loop_preview,
        stim_sig,
        stim_problem,
        digital=is_arduino,
        source_label=stim_label,
    )
    return error or stim_problem or ""


def sync_signal_generation_form(form, error: str, *, read_signal_file, update_signal_preview):
    """Synchronize signal generation controls, waveform preview, and range validation."""
    is_arduino = not hasattr(form, "out_range_min_in")
    source_kind = (
        form.signal_source_combo.currentData() if hasattr(form, "signal_source_combo") else "file"
    )
    is_file = source_kind == "file"
    if hasattr(form, "signal_duration_in"):
        form.signal_duration_in.setVisible(not is_file)
        form.signal_duration_label.setVisible(not is_file)
        form.signal_summary_label.setVisible(not is_file)
        form.signal_config_button.setVisible(not is_file)
        form.path_line_edit.setVisible(is_file)
        form.path_folder_browse.setVisible(is_file)
        form.signal_section_label.setText("Signal file" if is_file else "Signal parameters")

    if is_file:
        signal, problem = read_signal_file(form.path_line_edit.text())
        source_label = "Signal file"
    else:
        from .signal_generation_sources import SIGNAL_SOURCE_LABELS, generate_source_waveform

        source_label = SIGNAL_SOURCE_LABELS.get(source_kind, "Signal")
        bounds = (
            (0.0, 5.0)
            if is_arduino
            else (form.out_range_min_in.value(), form.out_range_max_in.value())
        )
        try:
            signal, summary = generate_source_waveform(
                source_kind,
                form.Ts_in.value(),
                form.signal_duration_in.value(),
                bounds,
                params=form.signal_source_settings.get(source_kind),
                arduino=is_arduino,
                unit=getattr(form, "engineering_unit", "V") or "V",
            )
            problem = None
            form.signal_summary_label.setText(summary)
        except ValueError as exc:
            signal, problem = None, str(exc)
            form.signal_summary_label.setText(problem)

    update_signal_preview(
        form.signal_preview,
        signal,
        problem,
        digital=is_arduino,
        source_label=source_label,
    )
    if signal is not None:
        columns = signal.shape[1] if signal.ndim == 2 else 1
        outputs = len(form.get_selected_channels())
        if columns > 1 and outputs and columns != outputs:
            problem = f"The signal file has {columns} columns but {outputs} output " + (
                "channel is selected." if outputs == 1 else "channels are selected."
            )
        elif not is_arduino and (
            signal.min() < form.out_range_min_in.value()
            or signal.max() > form.out_range_max_in.value()
        ):
            unit = getattr(form, "engineering_unit", "V") or "V"
            problem = (
                f"Signal values from {signal.min():.3g} to {signal.max():.3g} {unit} are outside "
                "the output range."
            )
        elif is_arduino and (signal.min() < 0.0 or signal.max() > 5.0):
            problem = (
                f"Signal values from {signal.min():.3g} to {signal.max():.3g} V are outside "
                "the Arduino 0–5 V range."
            )
    return signal, error or problem or ""


def sync_identification_sweep(workbench, form, error: str, *, identification_split_problem) -> str:
    """Update static-sweep button availability and check identification split validity."""
    setup = form.pareto_setup
    show_sweep = bool(form.multiobjective.isChecked() and setup and setup.sweep)
    form.run_static_sweep.setVisible(show_sweep)
    if not error:
        form.run_static_sweep.setEnabled(
            bool(
                workbench.family.isEnabled()
                and show_sweep
                and (workbench.family_key != "arduino" or workbench._firmware_worker is None)
            )
        )
        return identification_split_problem(form)
    form.run_static_sweep.setEnabled(False)
    return error


def summary_lines_pid(form) -> list[str]:
    lines = ["Controller   " + form.comboBox_type.currentText()]
    terms = [f"{form.doubleSpinBox_kp.value():g}"]
    if form.doubleSpinBox_ki.isEnabled():
        terms.append(f"{form.doubleSpinBox_ki.value():g}/s")
    if form.doubleSpinBox_kd.isEnabled():
        terms.append(f"{form.doubleSpinBox_kd.value():g} s")
    lines.append("C(s)   " + " + ".join(terms))
    unit = (
        form.lineEdit_unit.text()
        if form.comboBox_setpoint.currentIndex() == 2
        else form.comboBox_setpoint.currentText()
    )
    lines.append(f"Setpoint   {form.doubleSpinBox_setpoint.value():g} {unit}")
    return lines


def summary_lines_lqr(form, simulation: bool) -> list[str]:
    lines = []
    if simulation and hasattr(form, "Arduino_PWM_radio"):
        mode = "PWM (0–5 V)" if form.Arduino_PWM_radio.isChecked() else "Free output"
        lines.append("Output   " + mode)
    lines.append(
        "Matrices required   Not configured" if form.A is None else f"States   {form.n_states}"
    )
    lines.append("Reference   " + ("On" if form.yes_reference_radio.isChecked() else "Off"))
    return lines


def summary_lines_ddc(form, *, ddc_transfer, reference_model_check) -> list[str]:
    lines = []
    form.ddc_plant_model.setText(
        ddc_transfer("G(z)", form.lineEdit_numerator, form.lineEdit_denominator)
    )
    reference = ddc_transfer("M(z)", form.lineEdit_num_M, form.lineEdit_den_M)
    basis_count = form.plainTextEdit_beta.rows_spin.value()
    form.ddc_design_model.setText(
        f"{reference} &nbsp;·&nbsp; β basis functions: {basis_count}"
        f" &nbsp;·&nbsp; Instrument length: {form.spinBox_l.value()}"
    )
    lines.append(
        f"Setpoint   {form.doubleSpinBox_setpoint.value():g} · {form.comboBox_setpoint.currentText()}"
    )
    lines.append(reference_model_check(form.lineEdit_num_M, form.lineEdit_den_M))
    paths = {key: getattr(form, f"lineEdit_{key}_data_path").text().strip() for key in "uyrt"}
    paths = {key: path for key, path in paths.items() if path}
    form.ddc_files_model.setText(
        "Open loop uses u and y. Closed loop adds r. A combined recording can supply u, y and t."
    )
    if paths:
        selected = ", ".join(paths)
        form.ddc_files_model.setText(f"Files selected: {selected}")
        lines.append(f"Files selected   {selected}")
        combined_prbs = (
            os.path.basename(paths.get("u", "")).lower() in ("prbs.dat", "excitation.dat")
            and "y" not in paths
        )
        if combined_prbs:
            filename = os.path.basename(paths["u"])
            label = "PRBS" if filename.lower() == "prbs.dat" else "Excitation"
            lines.append(f"{label} file selected · Format checked on estimation")
        elif "u" in paths and "y" in paths:
            lines.append("Method   " + ("Closed loop" if "r" in paths else "Open loop"))
            lines.append("Time   " + ("File t" if "t" in paths else "Sample period"))
        else:
            lines.extend(f"Missing {key} for paired data" for key in "uy" if key not in paths)
    return lines


def summary_lines_step(form) -> list[str]:
    lines = [f"Step time   {form.step_on_s_in.value():g} s"]
    if hasattr(form, "step_range_min_in"):
        lines.append(
            f"Step   {form.step_range_min_in.value():g} → {form.step_range_max_in.value():g} {getattr(form, 'engineering_unit', 'V')}"
        )
    else:
        lines.append("Step   0 → 5 V")
    return lines


def summary_lines_model(form, *, identification_samples) -> list[str]:
    from ..utils.identification import (
        BASES,
        INFORMATION_CRITERIA,
        ORDER_SELECTION_METHODS,
        SELECTION_METHODS,
    )
    from .gui_helpers import identification_model_arguments

    lines = ["Excitation   " + form.inp_signal_combo.currentText()]
    auto_prbs = form.excitation_combo.currentData() == "prbs" and getattr(
        form, "automatic_prbs", False
    )
    if form.excitation_combo.currentData() == "prbs" and not auto_prbs:
        lines.append(f"Bits   {form.signal_bits}   /   Seed   {form.signal_seed}")
    if hasattr(form, "prbs_low"):
        label = "Levels" if form.excitation_combo.currentData() == "prbs" else "Output range"
        low, high = form.prbs_low, form.prbs_high
        if auto_prbs and not hasattr(form, "terminal_config_combo"):
            low, high = (int(level / 5 * 255) * 5 / 255 for level in (low, high))
        lines.append(f"{label}   {low:g} → {high:g} {getattr(form, 'engineering_unit', 'V')}")
    options = identification_model_arguments(form)
    lines.append("Estimator   " + options["estimator"])
    method = options.get("selection_method", "frols")
    criterion = INFORMATION_CRITERIA[options.get("information_criterion", "aic")]
    basis = BASES[options.get("basis", "polynomial")]
    description = SELECTION_METHODS[method]
    if method in ORDER_SELECTION_METHODS:
        description += f" · {criterion}"
    if form.multiobjective.isChecked() and form.pareto_setup and form.pareto_setup.method == "ails":
        description = "AILS · " + description
    lines.append(f"Model   {description} · {basis}")
    counts, _, notice = identification_samples(form)
    if notice:
        lines.append(notice)
    if form.identification_mode.currentData() == "live":
        lines.append(f"Live window   {form.perc_value:g}% validation target")
    elif counts is not None:
        train, valid = counts[:2]
        text = f"Planned samples   {max(0, train)} training / {valid} validation"
        if len(counts) == 3:
            text += f" / {counts[2]} test"
        lines.append(text)
        if form.offline_selection.isChecked():
            lines.append("Scoring   After search lag selection")
        else:
            lag = max(form.inp_lag, form.out_lag)
            lines.append(
                f"Validation   {max(0, valid - lag)} forecasts after {lag} initial samples"
            )
    elif auto_prbs:
        if form.offline_selection.isChecked() or form.multiobjective.isChecked():
            lines.append("Split   60% train / 20% valid / 20% test (1 PRBS period)")
        else:
            lines.append(f"Validation   {form.perc_value:g}% chronological split (1 PRBS period)")
    lines.append(f"Start identification at   {form.save_time_in.value():g} s")
    return lines


def summary_lines_send(form, signal, period) -> list[str]:
    lines = []
    if hasattr(form, "out_range_min_in"):
        lines.append(
            f"Output range   {form.out_range_min_in.value():g} to {form.out_range_max_in.value():g} {getattr(form, 'engineering_unit', 'V')}"
        )
        lines.append(
            "Timing   Host polling"
            if hasattr(form, "_industrial_state")
            else "Timing   Hardware-timed AO (software fallback if unsupported)"
        )
    else:
        lines.append("Clock   Firmware G2 or S1 if supported, otherwise host")
        lines.append("Digital output   5 V above 2.5 V, otherwise 0 V")
    lines.append("Signal file   " + form.path_line_edit.text())
    if signal is not None:
        if form.save_timestamps.isChecked():
            src = Path(
                form.path_line_edit.text().strip() or get_default_desktop_path()
            ).expanduser()
            base_dir = src if src.is_dir() else src.parent
            lines.append(f"Save to   {base_dir / 'signal_generation_...'}")
        samples, columns = signal.shape[0], (signal.shape[1] if signal.ndim == 2 else 1)
        lines.append(
            f"Signal   {samples} samples × {columns} column" + ("s" if columns > 1 else "")
        )
        if period and period.value() > 0:
            lines.append(f"Duration   {samples * period.value():g} s")
        lines.append(
            f"Range   {signal.min():.3g} to {signal.max():.3g} {getattr(form, 'engineering_unit', 'V')}"
        )
    return lines


def render_session_summary(device: str, lines: list[str], op_key: str, period) -> str:
    """Render the right-hand HTML session summary card."""
    summary = [
        '<b style="color:#005452">SESSION SUMMARY</b>',
        f"<h3>{escape(device or 'No device selected')}</h3>",
    ]
    for line in lines:
        name, _, value = line.partition("   ")
        summary.append(
            f'<p style="color:#334C62">{escape(name)} &nbsp; '
            f'<b style="color:#16325F">{escape(value)}</b></p>'
        )
    if op_key == "get" and period.value() > 0:
        spacing = period.value() * 1000
        summary.extend(
            [
                '<br><p style="color:#005452"><b>SAMPLE SPACING</b></p>',
                '<table width="96%" cellspacing="0"><tr>',
                '<td width="10%" style="border-left:1px solid #007574; border-right:1px solid #007574; border-bottom:1px solid #007574;">&nbsp;</td>'
                * 10,
                "</tr></table>",
                '<table width="96%" cellspacing="0"><tr><td width="30%">0</td>',
                f'<td width="40%" align="center">{5 * spacing:g}</td>',
                f'<td width="30%" align="right">{10 * spacing:g} ms</td></tr></table>',
            ]
        )
    return "".join(summary)
