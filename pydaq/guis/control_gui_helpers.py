"""LQR, PID, and DDC form configuration helpers extracted from ``gui_helpers``."""

from PySide6.QtWidgets import QDoubleSpinBox

from .realtime_plot import show_pid_equation_label


def open_lqr_matrices_window(widget, dialog_cls, simulate):
    """Open the LQR matrices dialog pre-populated with any cached matrices."""
    widget.Matrices = dialog_cls(simulate=simulate)

    if widget.A is not None:
        widget.Matrices.spin_states.setValue(widget.n_states)
        widget.Matrices.spin_inputs.setValue(widget.n_inputs)

        current_data = {
            "A": widget.A,
            "B": widget.B,
            "C": widget.C,
            "D": widget.D,
            "Q": widget.Q,
            "R": widget.R,
        }
        for key, value in current_data.items():
            if value is not None:
                widget.Matrices.default_matrices[key] = value
        widget.Matrices.update_sizes()

    widget.Matrices.dataEntered.connect(widget.update_values)
    widget.Matrices.show()


def apply_lqr_matrices(widget, data):
    """Store LQR state-space and weighting matrices on widget."""
    widget.A = data["A"]
    widget.B = data["B"]
    widget.C = data.get("C", None)
    widget.D = data.get("D", None)
    widget.Q = data["Q"]
    widget.R = data["R"]
    widget.n_states = data["n"]
    widget.n_inputs = data["m"]
    print("\n[PYDAQ] LQR matrices updated")


def apply_lqr_reference_values(widget, data):
    """Store LQR reference states and trajectory metadata on widget."""
    widget.X_ref = data["X"]
    widget.U_eq = data["U"]
    widget.is_trajectory = data.get("is_trajectory", False)
    widget.trajectory_steps = data.get("steps", 1)

    if widget.is_trajectory:
        widget.auto_update_duration()

    print(f"\n[PYDAQ] LQR Reference states updated. Trajectory mode: {widget.is_trajectory}")


def update_lqr_plot_options(widget):
    """Show or hide LQR plot axis selectors based on simulation and plotting mode."""
    simulate = widget.simulate_radio_group.checkedId() == -2
    if simulate or widget.yes_rt_plot_radio.isChecked() or widget.yes_ate_plot_radio.isChecked():
        widget.widget_axes.show()
        widget.label_axes.show()
    else:
        widget.widget_axes.hide()
        widget.label_axes.hide()


def auto_update_lqr_duration(widget):
    """Automatically update LQR session duration when trajectory mode is active."""
    if widget.is_trajectory and widget.yes_reference_radio.isChecked():
        new_duration = widget.trajectory_steps * widget.Ts_in.value()
        if hasattr(widget, "sesh_dur_in"):
            widget.sesh_dur_in.blockSignals(True)
            widget.sesh_dur_in.setValue(new_duration)
            widget.sesh_dur_in.blockSignals(False)


def update_pid_unit_visibility(widget):
    """Toggle PID unit and equation input widgets based on selected setpoint unit."""
    selected_unit = widget.comboBox_setpoint.currentText()
    if selected_unit == "Other":
        widget.widget_unit.show()
        widget.label_unit.show()
        widget.label_equation.show()
        widget.widget_equation.show()
        widget.label_i_equation.show()
    elif selected_unit == "Voltage (V)":
        widget.widget_unit.hide()
        widget.label_unit.hide()
        widget.label_equation.hide()
        widget.widget_equation.hide()
        widget.label_i_equation.hide()
    else:
        widget.widget_unit.hide()
        widget.label_unit.hide()
        widget.label_equation.show()
        widget.widget_equation.show()
        widget.label_i_equation.show()


def update_pid_type_fields(widget, index):
    """Enable the Kp/Ki/Kd fields corresponding to the chosen PID controller type."""
    flags = {
        0: (True, False, False),
        1: (True, True, False),
        2: (True, False, True),
        3: (True, True, True),
    }.get(index)
    if flags is not None:
        widget.enable_pid_parameters(*flags)


def set_pid_parameter_fields_enabled(widget, kp_enabled, ki_enabled, kd_enabled):
    """Enable or disable Kp/Ki/Kd spin boxes and reset disabled Ki/Kd gains to 0."""
    widget.doubleSpinBox_kp.setEnabled(kp_enabled)
    widget.doubleSpinBox_ki.setEnabled(ki_enabled)
    widget.doubleSpinBox_kd.setEnabled(kd_enabled)
    if not ki_enabled:
        widget.doubleSpinBox_ki.setValue(0)
    if not kd_enabled:
        widget.doubleSpinBox_kd.setValue(0)


def bind_ddc_simulation_defaults(form):
    """Give the simulated RC and its reference separate defaults from hardware."""
    from pydaq.data_driven_control import create_default_ncbt_basis

    groups = (
        ((form.doubleSpinBox_period,), (0.01,)),
        ((form.doubleSpinBox_setpoint,), (2.5,)),
        ((form.lineEdit_numerator, form.lineEdit_denominator), ("[0, 0.2]", "[1, -0.8]")),
        ((form.lineEdit_num_M, form.lineEdit_den_M), ("[0, 0.25]", "[1, -0.75]")),
        ((form.plainTextEdit_beta,), (repr(create_default_ncbt_basis(order=2)),)),
    )

    def read(fields):
        return tuple(
            field.value() if isinstance(field, QDoubleSpinBox) else field.text() for field in fields
        )

    hardware_defaults = [read(fields) for fields, _ in groups]
    drafts = {False: dict(enumerate(hardware_defaults)), True: {}}

    def switch(simulate):
        for index, (fields, example) in enumerate(groups):
            try:
                current = read(fields)
            except ValueError:
                continue  # Keep an unfinished coefficient edit in the form.
            drafts[not simulate][index] = current
            first = example if current == hardware_defaults[index] else current
            for field, value in zip(fields, drafts[simulate].get(index, first)):
                if isinstance(field, QDoubleSpinBox):
                    field.setValue(value)
                else:
                    field.setText(value)

    form.yes_simulate_radio.toggled.connect(switch)


def configure_ddc_simulation_cycle(dialog):
    """Set a complete PRBS period and a short closed-loop demonstration."""
    bits, bit_samples = 5, 14
    dialog.spin_prbs_bits.setValue(bits)
    dialog.spin_prbs_seed.setValue(1)  # End the PRBS with zeros to let the simulated RC discharge.
    dialog.spin_var_tb.setValue(bit_samples)
    samples = (2**bits - 1) * bit_samples
    dialog.spin_collection_time.setValue((samples - 1) * dialog.spin_ts.value())
    dialog.spin_control_time.setValue(2)


def set_ddc_sample_period(field, period):
    """Reject a period the experiment field would silently clamp."""
    minimum, maximum = field.minimum(), field.maximum()
    if not minimum <= period <= maximum:
        raise ValueError(f"Sample period must be at least {minimum:g} s and at most {maximum:g} s.")
    field.setValue(period)


def bind_pid_equation(widget):
    """Update the same equation label for changes to the controller type or gains."""
    widget.pushButton_confirm.hide()
    gains = (widget.doubleSpinBox_kp, widget.doubleSpinBox_ki, widget.doubleSpinBox_kd)

    def update():
        active = (gain.value() if gain.isEnabledTo(widget) else None for gain in gains)
        show_pid_equation_label(widget.image_layout, *active)

    widget.comboBox_type.currentIndexChanged.connect(update)
    for gain in gains:
        gain.valueChanged.connect(update)
    update()


def apply_pid_values(widget, value1, value2, value3, value4, value5):
    """Update PID gain spin boxes, controller type combo box, and setpoint."""
    widget.doubleSpinBox_kp.setValue(value1)
    widget.doubleSpinBox_ki.setValue(value2)
    widget.doubleSpinBox_kd.setValue(value3)
    widget.comboBox_type.setCurrentIndex(value4)
    widget.doubleSpinBox_setpoint.setValue(value5)
