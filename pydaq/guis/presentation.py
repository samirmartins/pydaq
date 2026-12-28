"""Shared workbench presentation for desktop dialogs."""

from PySide6.QtCore import QLocale
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QDoubleSpinBox, QTableWidget

DESKTOP_STYLE = """
QWidget { background: #E3EAF0; color: #16325F; }
QLabel, QCheckBox, QRadioButton { background: transparent; }
QLineEdit, QAbstractSpinBox, QComboBox, QTableView, QTextEdit, QPlainTextEdit, QAbstractItemView {
    background: white; color: #102942;
    selection-background-color: #005E5D; selection-color: white;
}
QComboBox { combobox-popup: 0; }
QComboBox QAbstractItemView, QComboBox QMenu {
    background: white; color: #102942; border: 1px solid #526C83;
}
QComboBox QAbstractItemView::item { min-height: 24px; padding: 2px 6px; }
QMenu::item { color: #102942; background: white; padding: 5px 14px; }
QMenu::item:selected { color: white; background: #005E5D; }
QHeaderView::section, QTabBar::tab { background: #CCDCE6; color: #102942; padding: 5px; }
QPushButton { background: #F5F8FA; border: 1px solid #526C83; border-radius: 4px; }
QPushButton:hover { background: #CBE4EA; border-color: #005E5D; }
QPushButton:pressed { background: #9FC9D3; border-color: #003D40; padding-top: 2px; padding-left: 2px; }
QWidget:disabled { color: #43576B; background: #D1DDE5; }
QRadioButton::indicator {
    width: 12px; height: 12px; border-radius: 8px; border: 2px solid #546D82; background: white;
}
QRadioButton::indicator:checked { background: #005E5D; border-color: #003D40; }
QRadioButton::indicator:disabled { border-color: #718496; background: #D1DDE5; }
QRadioButton::indicator:disabled:checked { background: #546D82; }
QCheckBox::indicator, QMenu::indicator, QAbstractItemView::indicator {
    width: 12px; height: 12px; border: 2px solid #546D82; border-radius: 3px; background: white;
}
QCheckBox::indicator:checked, QMenu::indicator:checked, QAbstractItemView::indicator:checked {
    border-color: #003D40; background: #007574;
}
QCheckBox::indicator:indeterminate, QAbstractItemView::indicator:indeterminate {
    border-color: #16325F; background: #85C8C0;
}
QCheckBox::indicator:disabled, QMenu::indicator:disabled, QAbstractItemView::indicator:disabled {
    border-color: #718496; background: #D1DDE5;
}
QCheckBox::indicator:disabled:checked, QMenu::indicator:disabled:checked,
QAbstractItemView::indicator:disabled:checked { background: #546D82; }
QCheckBox::indicator:disabled:indeterminate, QAbstractItemView::indicator:disabled:indeterminate {
    background: #8C9CAD;
}
"""


class _DecimalValidator(QValidator):
    """Normalize before Qt can interpret a comma as a thousands separator."""

    def validate(self, text, position):
        return self.parent().validate(text.replace(",", "."), position)

    def fixup(self, text):
        return self.parent().fixup(text.replace(",", "."))


def _compact_decimal(field, value):
    """Show only the decimals a value needs; the field keeps its full precision."""
    text = f"{value:.{field.decimals()}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def normalize_decimal_cell(item):
    """Accept a pasted decimal comma in a single numeric cell, never in a vector."""
    text = item.text()
    if text.count(",") == 1 and "." not in text:
        item.setText(text.replace(",", "."))


def numeric_format(widget):
    """Keep PYDAQ numbers independent of the host application's locale."""
    widget.setLocale(QLocale.c())
    for field in widget.findChildren(QDoubleSpinBox):
        field.lineEdit().setValidator(_DecimalValidator(field))
        field.textFromValue = lambda value, field=field: _compact_decimal(field, value)
        field.setValue(field.value())  # redraw with the compact text
    for table in widget.findChildren(QTableWidget):
        table.itemChanged.connect(normalize_decimal_cell)


# Generated dialog labels renamed to the workbench vocabulary.
DIALOG_LABELS = {
    "Controler type": "Controller type",
    "Fillter": "Filter",
    "True": "On",
    "False": "Off",
    "AI channels": "Input channels",
    "AO channels": "Output channels",
    "Sampling period (s)": "Sample period (s)",
    "BROWSE": "Browse",
    "TextLabel": "",
    "Percentage of data for validation": "Validation data (%)",
    "File path for X_ref (Mandatory)": "X_ref file",
    "File path for U_eq (Optional - Default 0)": "U_eq file (optional)",
}


def plain_wording(dialog):
    """Drop trailing colons and question marks, and write upper-case buttons in sentence case."""
    from PySide6.QtWidgets import QCheckBox, QLabel, QPushButton, QRadioButton

    for widget in (
        dialog.findChildren(QLabel)
        + dialog.findChildren(QRadioButton)
        + dialog.findChildren(QCheckBox)
    ):
        text = widget.text().strip()
        if text and not text.startswith("<") and "\n" not in text:
            text = text.rstrip(":?").strip()
            widget.setText(DIALOG_LABELS.get(text, text))
    for button in dialog.findChildren(QPushButton):
        text = DIALOG_LABELS.get(button.text().strip(), button.text().strip())
        button.setText(text.capitalize() if text.isupper() and len(text) > 1 else text)


def style_dialog(dialog):
    """Apply the compact palette locally so host applications keep their own style."""
    from PySide6.QtWidgets import QWidget

    numeric_format(dialog)
    plain_wording(dialog)
    # Resolve the generated form style before replacing it in an active Qt session.
    dialog.ensurePolished()
    for widget in dialog.findChildren(QWidget):
        if widget.styleSheet():
            widget.setStyleSheet("")
    dialog.setStyleSheet(
        DESKTOP_STYLE
        + """
        QLineEdit, QAbstractSpinBox, QComboBox, QTableView, QTextEdit {
            border: 1px solid #526C83; border-radius: 3px;
        }
        QAbstractSpinBox QLineEdit, QComboBox QLineEdit { border: none; }
        QGroupBox { font-weight: bold; border: 1px solid #91A6B6; margin-top: 12px; padding-top: 8px; }
        QGroupBox::title { subcontrol-origin: margin; left: 8px; }
        QPushButton { padding: 4px; }
        QProgressBar { background: #F5F8FA; border: 1px solid #526C83; text-align: center; }
        QProgressBar::chunk { background: #85C8C0; }
        QTabBar::tab:selected, #start_button:enabled, #upload_button:enabled,
        #pushButton_startstop:enabled, #save_button:enabled { background: #005E5D; color: white; }
        QWidget:focus { border: 2px solid #007574; }
    """
    )


def editor_layout(dialog, title, actions, context, width=990, height=650):
    """Give an existing Qt form a workbench header, context and fixed actions."""
    from PySide6 import QtCore as C
    from PySide6 import QtWidgets as W

    body = W.QWidget()
    body.setLayout(dialog.layout())
    body.setStyleSheet(dialog.styleSheet())
    dialog.setMinimumSize(0, 0)
    dialog.setMaximumSize(16777215, 16777215)
    layout = W.QGridLayout(dialog)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    header = W.QLabel("PYDAQ     /     " + title)
    header.setStyleSheet(
        "background:#16325F; color:white; font-size:18px; font-weight:bold; padding:16px 22px;"
    )
    layout.addWidget(header, 0, 0, 1, 2)
    dialog.editor_scroll = W.QScrollArea()
    dialog.editor_scroll.setWidgetResizable(True)
    dialog.editor_scroll.setFrameShape(W.QFrame.NoFrame)
    dialog.editor_scroll.setWidget(body)
    layout.addWidget(dialog.editor_scroll, 1, 0)
    dialog.context = W.QLabel(context)
    dialog.context.setTextFormat(C.Qt.PlainText)
    dialog.context.setWordWrap(True)
    dialog.context.setAlignment(C.Qt.AlignTop)
    dialog.context.setStyleSheet("background:#D0DFE9; padding:20px; color:#16325F; font-size:14px;")
    dialog.context.setFixedWidth(252)
    dialog.context.setSizePolicy(W.QSizePolicy.Fixed, W.QSizePolicy.Ignored)
    layout.addWidget(dialog.context, 1, 1)
    layout.setRowStretch(1, 1)
    footer = W.QFrame()
    footer.setStyleSheet("QFrame {background:#C7D7E2;}")
    buttons = W.QHBoxLayout(footer)
    buttons.setContentsMargins(18, 12, 18, 12)
    buttons.addStretch()
    if not actions:
        apply = W.QPushButton("Apply", objectName="applySettings")
        apply.clicked.connect(dialog.accept)
        actions = [apply]
    if len(actions) == 1:
        dialog.cancel_button = W.QPushButton("Cancel")
        dialog.cancel_button.clicked.connect(
            dialog.reject if isinstance(dialog, W.QDialog) else dialog.close
        )
        buttons.addWidget(dialog.cancel_button)
    for button in actions:
        button.setMaximumSize(16777215, 16777215)
        button.setMinimumHeight(34)
        button.setMinimumWidth(104)
        buttons.addWidget(button)
    # Keep the size hint stable when the primary action becomes enabled.
    actions[-1].setStyleSheet("""
        QPushButton { font-weight: bold; padding: 6px 14px; }
        QPushButton:enabled { background: #005E5D; color: white; }
        QPushButton:enabled:hover { background: #007574; }
        QPushButton:enabled:pressed { background: #003D40; padding: 7px 13px 5px 15px; }
    """)
    layout.addWidget(footer, 2, 0, 1, 2)
    dialog.resize(width, height)


def _cycle_sidebar(page, *groups):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFrame, QScrollArea, QVBoxLayout, QWidget

    layout = page.layout()
    old_sidebar = layout.takeAt(0).layout()
    panel = QWidget()
    fields = QVBoxLayout(panel)
    fields.setContentsMargins(0, 0, 4, 0)
    for group in groups:
        fields.addWidget(group)
    fields.addStretch()
    old_sidebar.deleteLater()
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setFixedWidth(306)
    scroll.setWidget(panel)
    layout.insertWidget(0, scroll)


def show_cycle_configuration(dialog, simulate):
    """Display the session and controller values passed to the cycle."""
    if simulate:
        target = "Simulation"
    else:
        if hasattr(dialog, "combo_terminal"):
            device = dialog.combo_device.currentText()
            output = dialog.combo_ao.currentText()
            terminal = f"   /   Terminal: {dialog.combo_terminal.currentText()}"
        else:
            device = dialog.combo_serial.currentText()
            output = dialog.combo_pwm.currentText()
            terminal = ""
        target = (
            f"{device or 'No device selected'}   /   "
            f"Input: {dialog.combo_ai.currentText() or '—'}   /   Output: {output or '—'}{terminal}"
        )
    dialog.cycle_target.setText(target)
    dialog.cycle_target.setHidden(simulate)
    dialog.cycle_settings.setPlainText(
        f"Instrument length: {dialog.spin_l.value()}\n\n"
        f"M(z) numerator: {dialog.edit_num_M.text()}\n"
        f"M(z) denominator: {dialog.edit_den_M.text()}\n\n"
        f"Controller basis β\n{dialog.edit_beta.toPlainText()}"
    )


def prepare_cycle(dialog, simulate):
    show_cycle_configuration(dialog, simulate)
    dialog.edit_rho.clear()
    dialog.label_samples_used.setText("0")
    dialog.label_estimation_time.setText("0.00000 s")
    dialog.label_design_status.setText("Not estimated")
    dialog.cycle_summary.setText("Starting cycle…")


def show_cycle_stage(dialog, state):
    dialog.label_state.setText(state)
    if state in ("COLLECTING", "DESIGNING"):
        dialog.tabs.setCurrentWidget(dialog.tab_prbs)
    elif state == "CONTROLLING":
        dialog.tabs.setCurrentWidget(dialog.tab_control)
    if state == "DESIGNING":
        dialog.label_status.setText("Estimating controller…")
        dialog.label_design_status.setText("Estimating")
    elif (
        state in ("ERROR", "FAILED", "STOPPED")
        and dialog.label_design_status.text() == "Estimating"
    ):
        dialog.label_design_status.setText("Stopped" if state == "STOPPED" else "Failed")


def style_cycle(dialog, board):
    """Keep cycle navigation and status visible as the worker switches tabs."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QFrame,
        QGridLayout,
        QHBoxLayout,
        QLabel,
        QPlainTextEdit,
        QPushButton,
        QSizePolicy,
    )

    style_dialog(dialog)
    dialog.setMinimumSize(760, 490)
    dialog.resize(1160, 740)
    header = QFrame(objectName="cycleHeader")
    header.setStyleSheet("#cycleHeader {background:#16325F;} #cycleHeader QLabel {color:white;}")
    heading = QHBoxLayout(header)
    heading.setContentsMargins(10, 10, 10, 10)
    dialog.cycle_heading = QLabel(f"Data-Driven Control   /   {board}")
    dialog.cycle_heading.setStyleSheet("font-size:18px; font-weight:bold;")
    dialog.cycle_period = QLabel(objectName="cycleSamplePeriod")
    heading.addWidget(dialog.cycle_heading, 1)
    heading.addWidget(dialog.cycle_period)
    dialog.layout().insertWidget(0, header)
    dialog.cycle_target = QLabel(wordWrap=True, textFormat=Qt.PlainText)
    dialog.layout().insertWidget(1, dialog.cycle_target)
    dialog.label_status.setTextFormat(Qt.PlainText)
    dialog.label_status.setWordWrap(True)

    period_field = dialog.spin_ts
    dialog.group_prbs.layout().labelForField(period_field).hide()
    period_field.hide()

    def update_period(seconds):
        period = f"{seconds * 1000:g} ms" if seconds < 1 else f"{seconds:g} s"
        dialog.cycle_period.setText(f"Sample period · {period} ({1 / seconds:g} Hz)")

    period_field.valueChanged.connect(update_period)
    update_period(period_field.value())
    dialog.cycle_summary = QLabel()
    dialog.cycle_summary.setStyleSheet("background:#C7D7E2; padding:6px;")
    dialog.layout().insertWidget(dialog.layout().count() - 1, dialog.cycle_summary)
    dialog.cycle_summary.setText("Ready to start")
    dialog.windowTitleChanged.connect(dialog.cycle_heading.setText)

    limits_note = QLabel("Applies to PRBS excitation and closed-loop output.", wordWrap=True)
    dialog.group_limits.layout().addRow(limits_note)
    result_fields = dialog.group_result.layout()
    rho_row = result_fields.takeRow(dialog.edit_rho)
    rho_label = rho_row.labelItem.widget()
    rho_label.setText("Coefficients ρ")
    rho_label.setBuddy(dialog.edit_rho)
    result_fields.insertRow(0, rho_label)
    result_fields.insertRow(1, dialog.edit_rho)
    dialog.edit_rho.setFixedHeight(86)
    stats = QGridLayout()
    for column, value in enumerate(
        (dialog.label_samples_used, dialog.label_estimation_time, dialog.label_design_status)
    ):
        field = result_fields.takeRow(value)
        label = field.labelItem.widget()
        if value is dialog.label_estimation_time:
            label.setText("Estimation time")
        stats.addWidget(label, 0, column)
        stats.addWidget(value, 1, column)
    result_fields.addRow(stats)
    dialog.cycle_settings_button = QPushButton("Controller settings", checkable=True)
    dialog.cycle_settings = QPlainTextEdit(readOnly=True)
    dialog.cycle_settings.setAccessibleName("Controller settings used in this cycle")
    dialog.cycle_settings.setFixedHeight(136)
    dialog.cycle_settings.hide()
    dialog.cycle_settings_button.toggled.connect(dialog.cycle_settings.setVisible)
    _cycle_sidebar(dialog.tab_prbs, dialog.group_prbs, dialog.group_limits, dialog.group_collection)
    _cycle_sidebar(
        dialog.tab_control,
        dialog.group_control,
        dialog.group_result,
        dialog.cycle_settings_button,
        dialog.cycle_settings,
        dialog.group_control_ind,
    )
    dialog.tabs.removeTab(dialog.tabs.indexOf(dialog.tab_ncbt))
    dialog.tab_ncbt.hide()
    dialog.group_ncbt.hide()
    dialog.group_arduino.hide()

    dialog.cycle_recording = QLabel(wordWrap=True, textFormat=Qt.PlainText)
    dialog.cycle_recording.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    footer = dialog.layout().itemAt(dialog.layout().count() - 1).layout()
    footer.insertWidget(0, dialog.cycle_recording, 1)
    for widget in (dialog.check_save, dialog.edit_path, dialog.button_browse):
        widget.hide()

    def update_recording():
        path = dialog.edit_path.text().strip()
        text = f"Save to   {path}" if path else "Save folder not set"
        dialog.cycle_recording.setText(text if dialog.check_save.isChecked() else "Save data off")

    dialog.check_save.toggled.connect(update_recording)
    dialog.edit_path.textChanged.connect(update_recording)
    update_recording()
    show_cycle_configuration(dialog, False)
    for page, title in (
        (dialog.tab_prbs, "01 Excitation collection"),
        (dialog.tab_control, "02   Closed-loop control"),
    ):
        dialog.tabs.setTabText(dialog.tabs.indexOf(page), title)
    dialog.tabs.tabBar().setStyleSheet("QTabBar::tab { padding: 8px 14px; font-weight:bold; }")
    dialog.button_start.setStyleSheet(
        "QPushButton:enabled { background: #005E5D; color: white; padding: 7px; }"
        "QPushButton:enabled:hover { background: #007574; }"
        "QPushButton:enabled:pressed { background: #003D40; padding: 8px 6px 6px 8px; }"
    )
    dialog.button_stop.setStyleSheet(
        "QPushButton:enabled { background: #983720; color: white; }"
        "QPushButton:enabled:hover { background: #B04328; }"
        "QPushButton:enabled:pressed { background: #6E2514; padding-top: 2px; padding-left: 2px; }"
    )


def feedback_mode(controller):
    timing = getattr(controller, "industrial_timing", None)
    if timing:
        return f"{timing.protocol.upper()} • host polling"
    clock = getattr(controller, "ni_timing", None)
    if clock:
        label = " [simulated]" if clock.simulated else ""
        return f"{clock.device}{label} • {clock.strategy} • {clock.source}"
    if getattr(controller, "timing", None):
        return (
            "Arduino periodic ADC"
            if hasattr(controller.timing, "host_events")
            else "Arduino host polling"
        )
    return "Simulation"


def save_ddc_recording(path, result, basis):
    """Save aligned signals in tables and asynchronous events in the timing record."""
    from ..utils.base import experiment_folder
    from ..utils.excitation import staged_recording

    if not result:
        return
    folder = experiment_folder(path, "data_driven_control")
    with staged_recording(folder) as staging:
        _write_ddc_recording(staging, result, basis)
    return folder


def _write_ddc_recording(folder, result, basis):
    import ast

    import numpy as np

    data = result.get("data", {}).copy()
    units = result.get("units")
    excitation = result.get("excitation")
    if excitation is not None:
        from ..utils.excitation import save_excitation_record

        save_excitation_record(
            folder,
            excitation,
            data.pop("collection_time"),
            data.pop("requested_prbs"),
            data.pop("collection_input"),
            data.pop("collection_output"),
            engineering_units=units,
        )
    time = data.pop("control_time", [])
    clocks = result.get("clocks", {})
    timing = result.get("timing", {}).copy()
    timing.update({phase: clock.summary() for phase, clock in clocks.items()})
    for key in ("requested_prbs", "control_action" if clocks else "pwm_level"):
        data.pop(key, None)
    if units is None:
        data.pop("requested_control", None)
    for phase in ("collection", "control"):
        # Arduino keeps the original firmware events. NI simulation uses the read time for both.
        if phase in clocks or timing.get(phase, {}).get("source") == "simulation":
            data.pop(f"{phase}_write_time", None)

    applied = ("pwm_count", "pwm_level") if clocks else ("applied_voltage_v", "control_action")
    tables = {
        "prbs.dat": (
            ("time_s", "collection_time"),
            ("applied_voltage_v", "collection_input"),
            ("measurement_v", "collection_output"),
        ),
        "measurement.dat": (("setpoint_v", "reference"), ("measurement_v", "measurement")),
        "control_action.dat": (applied, ("before_limits_v", "raw_control")),
    }
    if units is not None:
        tables = {
            "prbs.dat": (
                ("time_s", "collection_time"),
                ("applied_input", "collection_input"),
                ("measured_output", "collection_output"),
            ),
            "measurement.dat": (("setpoint", "reference"), ("measured_output", "measurement")),
            "control_action.dat": (
                ("applied_input", "control_action"),
                ("before_limits", "requested_control"),
            ),
        }
        timing["engineering_units"] = units
    for name, fields in tables.items():
        columns = {label: data.pop(key) for label, key in fields if key in data}
        if columns:
            np.savetxt(
                folder / name, np.column_stack(list(columns.values())), header=" ".join(columns)
            )
    np.savetxt(folder / "time.dat", time)
    if not timing and result.get("ok"):
        timing["source"] = "simulation"
    rho = result.get("rho")
    beta = result.get("beta")
    timing.update(
        controller_basis=beta if beta is not None else ast.literal_eval(basis),
        controller_coefficients=np.asarray(rho).tolist() if rho is not None else None,
        diagnostics=data,
    )
    from ..utils.base import save_timing_json

    save_timing_json(folder, timing)
    if excitation is None and result.get("prbs_design") is not None:
        save_timing_json(folder, result["prbs_design"], section="prbs_design")


def finish_cycle(dialog, result, collection_key, control_key):
    """Report only recorded samples and successful writes, including partial runs."""
    from PySide6.QtWidgets import QMessageBox

    data = result.get("data", {})
    count = len(data.get(collection_key, ()))
    controlled = len(data.get(control_key, ()))
    destination = "Memory only"
    path = dialog.edit_path.text().strip()
    if dialog.check_save.isChecked() and path:
        try:
            target = dialog.save_data(path)
        except (OSError, ValueError) as exc:
            destination = "Save incomplete"
            QMessageBox.critical(dialog, "Save data", str(exc))
        else:
            destination = f"Saved to {target}" if target and str(target) != path else "Saved"
    dialog.cycle_summary.setText(
        f"Collection {count} samples   /   Control {controlled} samples   /   {destination}"
    )
    if dialog.label_state.text() in ("ERROR", "FAILED"):
        return  # Keep the diagnostic already shown by the worker.
    if result.get("clocks"):
        timing = result["clocks"]
        modes = [
            f"{phase} {'periodic' if hasattr(c, 'host_events') else 'polled'}"
            for phase, c in timing.items()
        ]
        dialog.label_status.setText("Arduino • " + " / ".join(modes))
    elif result.get("timing"):
        modes = [
            f"{phase} {c['strategy']}" for phase, c in result["timing"].items() if "strategy" in c
        ]
        if modes:
            simulated = any(c.get("simulated") for c in result["timing"].values())
            dialog.label_status.setText(
                ("NI [simulated]" if simulated else "NI") + " • " + " / ".join(modes)
            )
