"""Shared assisted PRBS configuration for hardware and simulation."""

from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

from ..utils.prbs_design import PRBSSelection, design_prbs, prbs_record
from ..utils.prbs_step import (
    estimate_step,
    read_step_recording,
    saved_step_transition,
    session_step_recording,
)
from .presentation import editor_layout, style_dialog


class _PRBSDesignDialog(W.QDialog):
    def __init__(
        self,
        sample_period,
        max_duration,
        *,
        periods,
        reserve=0,
        min_period_samples=1,
        previous=None,
        parent=None,
    ):
        super().__init__(parent)
        self.sample_period = sample_period
        self.max_duration = max_duration
        self.periods = periods
        self.reserve = reserve
        self.min_period_samples = min_period_samples
        self.selection = None
        self.estimate = previous.estimate if previous else None
        self.source = previous.source if previous else "Entered dynamics"
        self.setWindowTitle("Auto-design PRBS")
        form = self.fields = W.QFormLayout(self)
        self.step_requested = False
        self.tau = self.time_field(previous.tau if previous else 0)
        self.settling = self.time_field(previous.settling_time if previous else 0)
        form.addRow("Sample period", W.QLabel(f"{sample_period:g} s"))
        form.addRow("Time available", W.QLabel(f"{max_duration:g} s"))
        form.addRow("Fastest time constant", self.tau)
        form.addRow("Settling time", self.settling)
        import_button = W.QPushButton("Load step recording…")
        import_button.clicked.connect(self.load_recording)
        form.addRow(import_button)
        self.fit_slot = W.QVBoxLayout()
        form.addRow(self.fit_slot)
        self.apply = W.QPushButton("Apply design")
        self.apply.clicked.connect(self.accept)
        style_dialog(self)
        editor_layout(self, "Auto-design PRBS", [self.apply], "", 820, 420)
        for field in (self.tau, self.settling):
            field.valueChanged.connect(self.change_dynamics)
        self.refresh()

    @staticmethod
    def time_field(value):
        field = W.QDoubleSpinBox(decimals=6, suffix=" s")
        field.setRange(0, 1e9)
        field.setValue(value)
        return field

    def change_dynamics(self):
        self.estimate = None
        self.source = "Entered dynamics"
        if self.fit_slot.count():
            self.fit_slot.takeAt(0).widget().deleteLater()
        self.refresh()

    def refresh(self):
        tau, settling = self.tau.value(), self.settling.value()
        self.selection = None
        if not tau or not settling:
            text = "Load a Step Response recording or enter the estimated time constant and settling time."
        else:
            try:
                plan = design_prbs(
                    tau,
                    settling,
                    self.sample_period,
                    self.max_duration - self.reserve * self.sample_period,
                    periods=self.periods,
                    min_period_samples=self.min_period_samples,
                    max_samples=1_000_000 - self.reserve,
                )
            except ValueError as error:
                text = str(error)
            else:
                self.selection = PRBSSelection(plan, tau, settling, self.source, self.estimate)
                time = (plan.samples + self.reserve) * self.sample_period
                text = (
                    f"{self.source}\n\nBit range: {tau / 10:g}–{tau / 3:g} s\n"
                    f"Selected bit: {plan.bit_duration:g} s ({plan.samples_per_bit} samples)\n"
                    f"Register order: {plan.bits}\n"
                    f"Periods: {plan.periods} × {plan.period_samples} samples\n"
                    f"Collection: {plan.samples + self.reserve} samples ({time:g} s)"
                )
                if self.estimate:
                    text += f"\nStep delay: {self.estimate.delay:g} s"
        self.context.setText(text)
        self.apply.setEnabled(self.selection is not None)

    def load_recording(self):
        directory = W.QFileDialog.getExistingDirectory(self, "Select Step Response recording")
        if directory:
            try:
                recording = read_step_recording(directory)
                edge = saved_step_transition(directory, len(recording[0]))
                self.use_recording(*recording, source="Saved Step Response", transition_time=edge)
                if edge is None:
                    self.context.setText(
                        self.context.text() + "\nStep time estimated from the first changed sample."
                    )
            except (OSError, ValueError) as error:
                W.QMessageBox.warning(self, "Step recording", str(error))

    def offer_session_step(self, host, target):
        if not getattr(host, "workbench", None) or not all(target[1:4]):
            return
        buttons = W.QHBoxLayout()
        self.open_step = W.QPushButton("Set up a step…")
        buttons.addWidget(self.open_step)
        self.open_step.clicked.connect(self.request_step)
        use_last = W.QPushButton("Use last Step Response")
        buttons.addWidget(use_last)
        use_last.setEnabled(host.prbs_step is not None)
        self.fields.addRow(buttons)

        def use_recorded():
            try:
                recording, transition = session_step_recording(host.prbs_step, target)
                self.use_recording(
                    *recording, source="Session Step Response", transition_time=transition
                )
            except ValueError as error:
                W.QMessageBox.warning(self, "Step recording", str(error))

        use_last.clicked.connect(use_recorded)

    def request_step(self):
        self.step_requested = True
        self.reject()

    def use_recording(self, time, command, response, *, source, transition_time=None):
        estimate = estimate_step(time, command, response, transition_time=transition_time)
        self.tau.setValue(estimate.tau)
        self.settling.setValue(estimate.settling_time)
        self.estimate = estimate
        self.source = source
        self.refresh()

        from .realtime_plot import RealtimePlotWidget

        if self.fit_slot.count():
            self.fit_slot.takeAt(0).widget().deleteLater()
        plot = RealtimePlotWidget(parent=self)
        plot.add_panel("step_fit", ylabel="Process output", xlabel="Time (s)")
        plot.add_curve("step_fit", "measured", label="Measured")
        plot.add_curve("step_fit", "fit", label="Step model")
        stride = max(1, len(time) // 1500)
        shown = time[::stride]
        plot.curve("measured").setData(shown, response[::stride])
        plot.curve("fit").setData(shown, estimate.predict(shown))
        plot.setMinimumHeight(160)
        self.fit_slot.addWidget(plot)


def open_workbench_step(host, target, period):
    """Prepare the Open-Loop Experiment form so the operator can review and start it."""
    board, device, ai, ao, terminal = target

    def navigate():
        desk = host.workbench
        desk.family.setCurrentIndex(0 if board == "arduino" else 1)
        desk.buttons.button(2).click()
        form = desk.form
        device_index = form.device_combo.findData(device)
        if board == "nidaq" and device_index == -1 and device in form.device_names:
            device_index = form.device_names.index(device)
        if device_index == -1:
            device_index = form.device_combo.findText(device)
        form.device_combo.setCurrentIndex(device_index)
        if terminal:
            form.terminal_config_combo.setCurrentText(terminal)
        form.Ts_in.setValue(period)
        ready = device_index >= 0
        for channel, actions, update in (
            (ai, form.ai_actions, form._update_ai_text),
            (ao, form.ao_actions, form._update_ao_text),
        ):
            selected = next((action for action in actions if action.text() == channel), None)
            if selected is None:
                ready = False
                continue
            selected.setChecked(True)
            for action in actions:
                if action is not selected:
                    action.setChecked(False)
            update()
        if not ready:
            form.device_combo.setCurrentIndex(-1)
        desk.sync()

    C.QTimer.singleShot(0, navigate)


def _ddc_context(dialog):
    if dialog.prbs_arduino:
        target = (
            dialog._incoming.get("simulate", False),
            dialog.combo_serial.currentData(),
            dialog.combo_ai.currentText(),
            dialog.combo_pwm.currentText(),
        )
    else:
        target = (
            dialog.cfg0.get("simulate", False),
            dialog.combo_device.currentData(),
            dialog.combo_ai.currentText(),
            dialog.combo_ao.currentText(),
            dialog.combo_terminal.currentText(),
        )
    fields = (
        dialog.spin_ts,
        dialog.spin_collection_time,
        dialog.spin_l,
        dialog.spin_vmin,
        dialog.spin_vmax,
        dialog.spin_umin,
        dialog.spin_umax,
    )
    return target + tuple(field.value() for field in fields) + (dialog.edit_beta.toPlainText(),)


def install_ddc_prbs_designer(dialog, *, arduino):
    """Add automatic step-based PRBS design to the DDC excitation collection tab."""
    dialog.prbs_arduino = arduino
    dialog.prbs_selection = None
    dialog.prbs_context = None
    dialog.auto_prbs = W.QCheckBox("Auto-design PRBS", checked=True)
    dialog.auto_prbs.setToolTip(
        "Automatically run a brief step test when collection starts to compute Bits and Tb_var."
    )
    dialog.prbs_summary = summary = W.QLabel(wordWrap=True)
    dialog.group_prbs.layout().addRow(summary)

    def refresh():
        enabled = dialog.auto_prbs.isChecked()
        dialog.spin_prbs_bits.setEnabled(not enabled)
        dialog.spin_var_tb.setEnabled(not enabled)
        if not enabled:
            dialog.prbs_selection = None
            dialog.prbs_context = None
            summary.clear()
            return
        selection = dialog.prbs_selection
        if selection is None or dialog.prbs_context != _ddc_context(dialog):
            summary.setText("Auto PRBS · step test runs automatically when collection starts.")
        else:
            plan = selection.plan
            summary.setText(f"Auto PRBS · {plan.samples} samples · {plan.duration:g} s")

    for field in (
        dialog.spin_ts,
        dialog.spin_collection_time,
        dialog.spin_l,
        dialog.spin_vmin,
        dialog.spin_vmax,
        dialog.spin_umin,
        dialog.spin_umax,
    ):
        field.valueChanged.connect(refresh)
    dialog.auto_prbs.toggled.connect(refresh)
    dialog._refresh_ddc_prbs = refresh
    refresh()


def _measure_ddc_step(dialog, config, progress, *, low, high):
    """Run a settled step test on the DDC simulated plant or hardware target."""
    import numpy as np

    from ..utils.prbs_step import SettledStep

    ts = float(config["Ts"])
    arduino = dialog.prbs_arduino
    progress.set_stage(f"Step 1 of 3 · Applying step response ({low:g} → {high:g} V)…", 20)
    if config.get("simulate"):
        from scipy import signal as scipy_signal

        b = np.asarray(config["plant_num"] if arduino else config["pn"], dtype=float).reshape(-1)
        a = np.asarray(config["plant_den"] if arduino else config["pd"], dtype=float).reshape(-1)
        b, a = np.trim_zeros(b, "b"), np.trim_zeros(a, "b")
        if b.size == 0 or np.all(b == 0) or a.size == 0 or a[0] == 0:
            raise ValueError("Invalid simulated plant coefficients for automatic PRBS step.")
        a0 = a[0]
        b, a = b / a0, a / a0
        zi = np.zeros(max(len(a), len(b)) - 1, dtype=float)
        probe = SettledStep(resolution=0.001, limits=(min(low, high) - 10.0, max(low, high) + 10.0))
        max_steps = min(
            20000, max(300, int(round(max(20.0, dialog.spin_collection_time.value() * 4) / ts)))
        )
        times, inputs, outputs = [], [], []
        plateau = step_time = None
        cmd = low
        for k in range(max_steps):
            if progress.cancelled:
                raise ValueError("Automatic PRBS design cancelled.")
            t = k * ts
            y_arr_step, zi = scipy_signal.lfilter(b, a, [float(cmd)], zi=zi)
            y = float(y_arr_step[0])
            times.append(t)
            inputs.append(cmd)
            outputs.append(y)
            if step_time is None and probe.baseline_ready(outputs):
                cmd = high
                step_time = (k + 1) * ts
            elif step_time is not None and (k % probe.window == 0):
                start = probe.plateau_start(times, inputs, outputs)
                if start is not None:
                    plateau = start
                    break
        if plateau is None or step_time is None:
            raise ValueError(f"Step did not settle within the time limit. {probe.reason}")
        t_arr, u_arr, y_arr = np.asarray(times), np.asarray(inputs), np.asarray(outputs)
        progress.update_step(t_arr, u_arr, y_arr)
        return t_arr[plateau:], u_arr[plateau:], y_arr[plateau:], step_time

    from ..system_identification import SystemIdentification

    limit_s = max(10.0, dialog.spin_collection_time.value())
    if "industrial_io" in config:
        probe_model = SystemIdentification(
            ts=ts,
            session_duration=limit_s,
            ao_min=low,
            ao_max=high,
            save=False,
            automatic_prbs=True,
        )
        probe_model._industrial_io = config["industrial_io"]
    elif arduino:
        probe_model = SystemIdentification(
            device="Arduino",
            com=config["port"],
            ts=ts,
            session_duration=limit_s,
            ao_min=low,
            ao_max=high,
            ai_channels=[f"A{config['ai_index']}"],
            ao_channels=[f"D{config['pwm_pin']}"],
            save=False,
            automatic_prbs=True,
        )
    else:
        probe_model = SystemIdentification(
            device=config["device"],
            ts=ts,
            session_duration=limit_s,
            ao_min=low,
            ao_max=high,
            ai_channels=[config["ai"].rsplit("/", 1)[-1]],
            ao_channels=[config["ao"].rsplit("/", 1)[-1]],
            terminal=config["terminal"],
            save=False,
            automatic_prbs=True,
        )
    probe_model.show_step_progress = False
    ok = probe_model._automatic_prbs_preflight(
        ts, arduino=arduino, progress_dialog=progress, industrial="industrial_io" in config
    )
    if not ok or probe_model.prbs_selection is None or probe_model.prbs_selection.estimate is None:
        raise ValueError(probe_model.identification_error or "Automatic PRBS step failed.")
    return probe_model.prbs_selection.estimate


def configure_ddc_prbs(dialog, config):
    if not dialog.auto_prbs.isChecked():
        return config

    from ..utils.arduino_blocks import adc_scan_floor
    from ..utils.excitation import instrument_minimum
    from ..utils.prbs_design import suggest_prbs_timing
    from ..utils.timing import sample_count

    low, high, lower, upper = (
        box.value()
        for box in (dialog.spin_vmin, dialog.spin_vmax, dialog.spin_umin, dialog.spin_umax)
    )
    if not lower <= low < high <= upper:
        raise ValueError("The two PRBS levels must be distinct and within the control limits.")
    if dialog.prbs_arduino and not config["simulate"]:
        from .data_driven_control_window_dialog import _pwm_count

        if not 0 <= low < high <= 5 or _pwm_count(low) == _pwm_count(high):
            raise ValueError("The two PRBS levels produce the same Arduino PWM value.")

    minimum = max(20, instrument_minimum(dialog.spin_l.value(), len(dialog.edit_beta.beta())))
    ts = float(config["Ts"])
    duration = float(dialog.spin_collection_time.value())

    progress = AutoPRBSProgressDialog(
        dialog, show_pwm_axis=not config.get("simulate") and "port" in config
    )
    progress.show()
    try:
        measured = _measure_ddc_step(dialog, config, progress, low=low, high=high)
        progress.set_stage("Step 2 of 3 · Estimating plant dynamics…", 65)
        if isinstance(measured, tuple):
            t_arr, u_arr, y_arr, step_time = measured
            estimate = estimate_step(t_arr, u_arr, y_arr, transition_time=step_time)
        else:
            estimate = measured
        progress.set_stage("Step 3 of 3 · Designing PRBS…", 90)
        min_ts = (
            adc_scan_floor("precision", 1) / 1e6
            if dialog.prbs_arduino and not config["simulate"]
            else 1e-4
        )
        suggestion = suggest_prbs_timing(
            estimate.tau,
            estimate.settling_time,
            ts,
            duration,
            periods=1,
            min_period_samples=minimum,
            max_samples=1_000_000,
            min_sample_period=min_ts,
        )
    finally:
        progress.close()
        progress.deleteLater()

    allow_partial = False
    if not suggestion.needs_suggestion:
        plan = suggestion.plan
    else:
        choice = ask_prbs_timing_suggestion(
            estimate.tau, estimate.settling_time, ts, duration, suggestion, parent=dialog
        )
        if choice == "suggested":
            plan = suggestion.suggested_plan
            ts = suggestion.suggested_period
            duration = suggestion.suggested_duration
            dialog.spin_ts.setValue(ts)
            dialog.spin_collection_time.setValue(duration)
            config["Ts"] = ts
            if "collection_time" in config:
                config["collection_time"] = duration
        elif choice == "keep":
            plan = suggestion.fallback_plan
            allow_partial = True
        else:
            raise ValueError("Automatic PRBS design cancelled.")

    dialog.spin_prbs_bits.setValue(plan.bits)
    dialog.spin_var_tb.setMaximum(max(dialog.spin_var_tb.maximum(), plan.samples_per_bit))
    dialog.spin_var_tb.setValue(plan.samples_per_bit)
    selection = PRBSSelection(
        plan, estimate.tau, estimate.settling_time, "Automatic step", estimate
    )
    dialog.prbs_selection = selection
    dialog.prbs_context = _ddc_context(dialog)
    dialog._refresh_ddc_prbs()

    if dialog.prbs_arduino:
        config["prbs_bits"] = plan.bits
        config["var_tb"] = plan.samples_per_bit
    else:
        config["bits"] = plan.bits
        config["tb"] = plan.samples_per_bit
    cycles = sample_count(duration, ts) if allow_partial else plan.samples
    config["cycles"] = cycles
    if "collection_time" in config:
        config["collection_time"] = duration if allow_partial else plan.duration
    config["prbs_selection"] = selection
    return config


def ddc_prbs_record(config, recorded, *, arduino):
    selection = config.get("prbs_selection")
    if selection is None:
        return None
    seed, low, high = ("prbs_seed", "v_min", "v_max") if arduino else ("seed", "vmin", "vmax")
    return prbs_record(
        selection.plan,
        seed=config[seed],
        low=config[low],
        high=config[high],
        expected=config["cycles"],
        acquired=recorded,
        selection=selection,
    )


class AutoPRBSProgressDialog(W.QDialog):
    """Compact progress screen shown while PYDAQ applies the step test and designs PRBS."""

    def __init__(self, parent=None, *, show_pwm_axis=False, input_unit="V", output_unit="V"):
        super().__init__(parent)
        from .realtime_plot import RealtimePlotWidget

        self.cancelled = False
        self.setWindowTitle("PYDAQ — Auto-designing PRBS")
        self.resize(580, 380)
        layout = W.QVBoxLayout(self)
        layout.addWidget(W.QLabel("<b>Auto-designing PRBS — please wait</b>"))
        self.stage_label = W.QLabel("Step 1 of 3 · Measuring step response…", wordWrap=True)
        layout.addWidget(self.stage_label)
        self.progress = W.QProgressBar()
        self.progress.setRange(0, 0)
        layout.addWidget(self.progress)
        self.plot = RealtimePlotWidget(parent=self)
        if input_unit == output_unit == "V":
            self.plot.add_panel("step", ylabel="Voltage (V)", xlabel="Time (s)")
        else:
            self.plot.add_panel("step", ylabel=f"Applied input ({input_unit})", xlabel="Time (s)")
            self.plot.add_panel(
                "response", ylabel=f"Measured output ({output_unit})", xlabel="Time (s)"
            )
        if show_pwm_axis:
            self.plot.add_pwm_axis("step")
        self.plot.add_curve("step", "inp", label="Applied step", step_mode=True)
        self.plot.add_curve(
            "response" if input_unit != "V" or output_unit != "V" else "step",
            "out",
            label="Measured output",
        )
        layout.addWidget(self.plot, 1)
        footer = W.QHBoxLayout()
        footer.addWidget(
            W.QLabel("The experiment will start automatically once the PRBS design is ready.")
        )
        footer.addStretch()
        self.cancel_button = W.QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)
        layout.addLayout(footer)
        style_dialog(self)

    def set_stage(self, text, percent=None):
        self.stage_label.setText(text)
        if percent is None:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 100)
            self.progress.setValue(int(max(0, min(100, percent))))
        W.QApplication.processEvents()

    def update_step(self, time, inp, out, *, inp_times=None, initial=None):
        if len(time):
            stride = max(1, len(time) // 1500)
            t = time[::stride]
            if inp_times is not None:
                from ..utils.base import align_held_input_for_plot

                x_in, y_in = align_held_input_for_plot(time, inp, inp_times, initial=initial)
                self.plot.update_curve("inp", x_in, y_in, track_time=False)
            else:
                self.plot.update_curve("inp", t, inp[::stride])
            self.plot.update_curve("out", t, out[::stride])
        W.QApplication.processEvents()

    def reject(self):
        self.cancelled = True
        super().reject()


class PRBSTimingSuggestionDialog(W.QDialog):
    """Compare the user's timing settings with PYDAQ's suggestion after measuring the step."""

    def __init__(
        self,
        tau,
        settling_time,
        current_period,
        current_duration,
        suggestion,
        *,
        show_duration=True,
        parent=None,
    ):
        super().__init__(parent)
        self.choice = "cancel"
        self.setWindowTitle("PYDAQ — PRBS timing suggestion")
        self.resize(620, 315)
        layout = W.QVBoxLayout(self)
        self.header_label = W.QLabel(
            f"<b>Measured plant dynamics</b> · τ = {tau:.4g} s · Settling time = {settling_time:.4g} s"
        )
        layout.addWidget(self.header_label)
        reason = W.QLabel(suggestion.reason, wordWrap=True)
        layout.addWidget(reason)

        plan = suggestion.suggested_plan
        period_changed = abs(suggestion.suggested_period - current_period) > 1e-9
        rows = [
            (
                "Sample period (Ts)",
                f"{current_period:.4g} s",
                f"{suggestion.suggested_period:.4g} s"
                if period_changed
                else f"{current_period:.4g} s (unchanged)",
            ),
        ]
        if show_duration:
            dur_changed = abs(suggestion.suggested_duration - current_duration) > 1e-8
            rows.append(
                (
                    "Session duration",
                    f"{current_duration:.4g} s",
                    f"{suggestion.suggested_duration:.4g} s"
                    if dur_changed
                    else f"{current_duration:.4g} s (unchanged)",
                )
            )
        sample_unit = "sample" if plan.samples_per_bit == 1 else "samples"
        rows.append(
            (
                "PRBS (Bits / Tb_var)",
                "—",
                f"{plan.bits} bits / {plan.samples_per_bit} {sample_unit} ({plan.bit_duration:.4g} s/bit)",
            )
        )

        self.table = W.QTableWidget(len(rows), 3)
        self.table.setHorizontalHeaderLabels(("Parameter", "Your setting", "Suggested by PYDAQ"))
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(W.QAbstractItemView.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
        for row_idx, values in enumerate(rows):
            for col_idx, value in enumerate(values):
                self.table.setItem(row_idx, col_idx, W.QTableWidgetItem(value))
        self.table.setMaximumHeight(130)
        layout.addWidget(self.table)

        buttons = W.QHBoxLayout()
        self.cancel_button = W.QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        self.keep_button = W.QPushButton("Keep my settings")
        self.keep_button.clicked.connect(lambda: self._choose("keep"))
        self.accept_suggested_button = W.QPushButton("Use suggested and continue")
        self.accept_suggested_button.setObjectName("start_button")
        self.accept_suggested_button.clicked.connect(lambda: self._choose("suggested"))
        buttons.addWidget(self.cancel_button)
        buttons.addStretch()
        buttons.addWidget(self.keep_button)
        buttons.addWidget(self.accept_suggested_button)
        layout.addLayout(buttons)
        style_dialog(self)

    def _choose(self, value):
        self.choice = value
        self.accept()


def ask_prbs_timing_suggestion(
    tau,
    settling_time,
    current_period,
    current_duration,
    suggestion,
    *,
    show_duration=True,
    parent=None,
):
    """Show the timing suggestion dialog and return 'suggested', 'keep', or 'cancel'."""
    dialog = PRBSTimingSuggestionDialog(
        tau,
        settling_time,
        current_period,
        current_duration,
        suggestion,
        show_duration=show_duration,
        parent=parent,
    )
    return dialog.choice if dialog.exec() else "cancel"
