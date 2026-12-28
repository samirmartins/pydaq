"""PRBS and system-identification configuration dialog helpers for PYDAQ GUIs."""

import warnings

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from pydaq.utils.excitation import generate_excitation
from pydaq.utils.timing import sample_count

from .realtime_plot import RealtimePlotWidget

_IDENTIFICATION_FIELDS = {
    "degree": "degree",
    "out_lag": "out_lag",
    "inp_lag": "inp_lag",
    "num_info_values": "num_info_val",
    "estimator": "estimator",
    "ext_lsq": "ext_lsq",
    "perc_value": "perc_value",
}


def add_prbs_levels(config, low, high, *, limits=(-10, 10)):
    """Add the PRBS low and high output levels to the excitation dialog; each stays on its side of the other."""
    grid = config.ui.prbs_tb_var_in.parentWidget().layout()
    row = grid.rowCount()
    unit = getattr(config, "engineering_unit", "V")
    config.prbs_levels = []
    for offset, (name, text, value) in enumerate(
        (("low_in", "Low level (V)", low), ("high_in", "High level (V)", high))
    ):
        text = text.replace("(V)", f"({unit})")
        spin = QDoubleSpinBox(
            config.ui.prbs_tb_var_in.parentWidget(), decimals=3, singleStep=0.1, suffix=f" {unit}"
        )
        spin.setRange(*limits)
        spin.setValue(value)
        spin.setAccessibleName(text)
        setattr(config, name, spin)
        label = QLabel(text)
        grid.addWidget(label, row + 2 * offset, 0)
        grid.addWidget(spin, row + 2 * offset + 1, 0)
        config.prbs_levels.extend((label, spin))
    config.low_in.setMaximum(high - 0.001)
    config.high_in.setMinimum(low + 0.001)
    config.low_in.valueChanged.connect(lambda v: config.high_in.setMinimum(v + 0.001))
    config.high_in.valueChanged.connect(lambda v: config.low_in.setMaximum(v - 0.001))


def add_prbs_preview(config, period, duration):
    """Plot the excitation the session will apply and how many sequence periods it holds."""
    panel = QVBoxLayout()
    panel.setAlignment(Qt.AlignTop)
    apply = config.findChild(QPushButton, "applySettings")
    config.layout().removeWidget(config.context)
    config.context.setFixedWidth(350)
    config.context.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Maximum)
    config.context.setMaximumHeight(125)
    panel.addWidget(config.context)
    config.preview = RealtimePlotWidget(parent=config)
    config.preview.add_panel(
        "prbs", ylabel=f"Output ({getattr(config, 'engineering_unit', 'V')})", xlabel="Time (s)"
    )
    if config.prbs_arduino:
        config.preview.add_pwm_axis("prbs")
    config.preview.add_curve("prbs", "prbs", label="PRBS")
    config.preview.setFixedWidth(350)
    config.preview.setMinimumHeight(140)
    config.preview.setMaximumHeight(185)
    panel.addWidget(config.preview)
    config.layout().addLayout(panel, 1, 1)
    manual_count = sample_count(duration, period) if period > 0 else 0

    def draw():
        count = manual_count
        automatic = config.auto_design.isChecked()
        show_levels = not config.prbs_arduino or automatic
        low, high = (config.low_in.value(), config.high_in.value()) if show_levels else (0, 5)
        seed = config.ui.prbs_seed_in.text().strip()
        try:
            seed_value = int(seed) if seed else None
        except ValueError:
            config.context.setText("Enter an integer PRBS seed.")
            apply.setEnabled(False)
            return
        if automatic:
            config.preview.curve("prbs").setData([], [])
            if config.prbs_arduino:
                low, high = (int(level / 5 * 255) * 5 / 255 for level in (low, high))
            issue = ""
            if low >= high:
                issue = "Choose distinct applied levels for the step."
            elif period <= 0 or duration / period < 50:
                issue = "Increase the session duration or decrease the sample period for the step."
            config.context.setText(
                issue
                or (
                    f"Applied step   {low:g} → {high:g} V\n\n"
                    f"Up to {duration:g} s to verify settling. The PRBS preview depends on the measured step."
                )
            )
            apply.setEnabled(not issue)
            return
        apply.setEnabled(True)
        if not count:
            config.context.setText("Set a positive sample period to preview the PRBS.")
            return
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # The dialog only offers available lengths
            waveform = generate_excitation(
                "prbs",
                count,
                period,
                bits=config.ui.prbs_bits_in.value(),
                seed=seed_value,
                samples_per_bit=config.ui.prbs_tb_var_in.value(),
                low=low,
                high=high,
            )
        config.preview.curve("prbs").setData(
            np.arange(count) * period, waveform.values, stepMode="right"
        )
        length = waveform.block_samples
        config.context.setText(
            f"Sequence of {length} samples ({length * period:g} s).\n"
            f"The session holds {count / length:.2g} periods of it."
        )

    for field in (
        config.ui.prbs_bits_in,
        config.ui.prbs_tb_var_in,
        *([config.low_in, config.high_in] if hasattr(config, "low_in") else []),
    ):
        field.valueChanged.connect(draw)
    config.ui.prbs_seed_in.textChanged.connect(draw)
    draw()
    return draw


def apply_identification_prbs(widget, experiment):
    multiobjective = getattr(widget, "multiobjective", None)
    if multiobjective and multiobjective.isChecked():
        experiment.pareto_setup = widget.pareto_setup
        if experiment.pareto_setup is None:
            raise ValueError("Configure the static curve in Pareto settings.")
    offline = getattr(widget, "offline_selection", None)
    experiment.offline_search = bool(
        offline
        and offline.isChecked()
        and experiment.pareto_setup is None
        and widget.identification_mode.currentData() == "fixed"
    )
    kind = widget.excitation_combo.currentData()
    if kind != "prbs":
        if kind not in widget.excitation_settings:
            raise ValueError("Configure the selected excitation before starting.")
        experiment.excitation_kind = kind
        experiment.excitation_parameters = widget.excitation_settings[kind].copy()
        return
    experiment.automatic_prbs = getattr(widget, "automatic_prbs", False)
    experiment.show_step_progress = experiment.automatic_prbs


def open_prbs_config_dialog(widget, dialog_cls):
    """Open the PRBS configuration dialog and store accepted settings."""
    from ..utils.prbs_design import excitation_padding
    from .gui_helpers import show_error

    if widget.excitation_combo.currentData() != "prbs":
        from .excitation_editor import open_excitation_editor

        arduino = not hasattr(widget, "terminal_config_combo")
        period = widget.Ts_in.value()
        if arduino:
            period = round(period * 1e6) / 1e6
        mode = getattr(widget, "identification_mode", None)
        live = mode is not None and mode.currentData() == "live"
        prefix, suffix = (
            excitation_padding(widget.save_time_in.value(), period, arduino=arduino, live=live)
            if period > 0
            else (0, 0)
        )
        bounds = (0, 5) if arduino else (widget.prbs_low, widget.prbs_high)
        open_excitation_editor(
            widget,
            period,
            widget.sesh_dur_in.value(),
            bounds,
            prefix=prefix,
            suffix=suffix,
            pwm="floor" if arduino else None,
        )
        return
    config = dialog_cls()
    config.ui.prbs_bits_in.setValue(widget.signal_bits)
    config.ui.prbs_seed_in.setText(str(widget.signal_seed))
    config.ui.prbs_tb_var_in.setMaximum(
        max(config.ui.prbs_tb_var_in.maximum(), widget.signal_var_tb)
    )
    config.ui.prbs_tb_var_in.setValue(widget.signal_var_tb)
    config.ui.prbs_seed_in.setCursorPosition(len(str(widget.signal_seed)))
    arduino = config.prbs_arduino = not hasattr(widget, "terminal_config_combo")

    period, duration = widget.Ts_in.value(), widget.sesh_dur_in.value()
    if arduino:
        period = round(period * 1e6) / 1e6
    low, high = (
        getattr(widget, "automatic_prbs_levels", (0.0, 5.0))
        if arduino
        else (widget.prbs_low, widget.prbs_high)
    )
    config.auto_design = QCheckBox("Auto-design PRBS")
    config.auto_design.setToolTip(
        "Use a step response to determine the register length and samples per bit."
    )
    config.auto_design.setChecked(getattr(widget, "automatic_prbs", False))
    grid = config.ui.widget.layout()
    grid.addWidget(config.auto_design, grid.rowCount(), 0)
    limits = (0, 5) if arduino else (-10, 10)
    if hasattr(widget, "_industrial_state"):
        from .industrial_forms import selected_io

        config.engineering_unit = widget.engineering_unit
        limits = (-1e6, 1e6)
        if widget._industrial_state.is_connected:
            outputs = selected_io(widget)[2]
            if outputs:
                tag = outputs[0]
                limits = (
                    max(-1e6, tag.min_eng) if tag.min_eng is not None else -1e6,
                    min(1e6, tag.max_eng) if tag.max_eng is not None else 1e6,
                )
                if not limits[0] <= low < high <= limits[1]:
                    low, high = limits
    add_prbs_levels(config, low, high, limits=limits)
    redraw = add_prbs_preview(config, period, duration)

    def toggle(automatic):
        config.ui.prbs_bits_in.setEnabled(not automatic)
        config.ui.prbs_tb_var_in.setEnabled(not automatic)
        for control in config.prbs_levels:
            control.setVisible(automatic or not arduino)
        redraw()

    config.auto_design.toggled.connect(toggle)
    toggle(config.auto_design.isChecked())
    if not config.exec():
        return
    seed = config.ui.prbs_seed_in.text().strip()
    try:
        actual_seed = int(seed) if seed else widget.signal_seed
    except ValueError:
        show_error("Enter an integer PRBS seed.")
        return
    widget.automatic_prbs = config.auto_design.isChecked()
    widget.automatic_prbs_levels = config.low_in.value(), config.high_in.value()
    widget.prbs_low, widget.prbs_high = (
        (0.0, 5.0) if arduino and not widget.automatic_prbs else widget.automatic_prbs_levels
    )
    widget.signal_bits = config.ui.prbs_bits_in.value()
    widget.signal_seed = actual_seed
    widget.signal_var_tb = config.ui.prbs_tb_var_in.value()


def identification_model_arguments(widget, *, editing=False):
    settings = getattr(widget, "identification_options", {}).copy()
    settings.update(
        {key: getattr(widget, attribute) for key, attribute in _IDENTIFICATION_FIELDS.items()}
    )
    if not editing and getattr(widget, "pareto_setup", None) and widget.multiobjective.isChecked():
        from ..utils.multiobjective_identification import pareto_settings

        return pareto_settings(settings, widget.pareto_setup.method)
    return settings


def open_sysident_config_dialog(widget, dialog_cls):
    """Open the SysIdentPy configuration dialog and store updated settings on widget."""
    mode = getattr(widget, "identification_mode", None)
    multiobjective = getattr(widget, "multiobjective", None)
    allow_offline = bool(
        mode is not None
        and mode.currentData() == "fixed"
        and not (multiobjective and multiobjective.isChecked())
    )
    config = dialog_cls(allow_offline=allow_offline)
    from ..system_identification import ESTIMATORS

    choices = {text: ESTIMATORS[key] for text, key in widget.estimators_handle_dict.items()}
    config.load(identification_model_arguments(widget, editing=True), choices)
    offline = getattr(widget, "offline_selection", None)
    if offline is not None and hasattr(config, "offline_selection"):
        config.offline_selection.setChecked(offline.isChecked())
    if config.exec() == 0:
        return

    settings = config.settings()
    settings["estimator"] = widget.estimators_handle_dict[settings["estimator"]]
    for key, attribute in _IDENTIFICATION_FIELDS.items():
        setattr(widget, attribute, settings.pop(key))
    widget.identification_options = settings
    if offline is not None and hasattr(config, "offline_selection") and allow_offline:
        offline.setChecked(config.offline_selection.isChecked())
