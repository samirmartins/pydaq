"""Native desktop navigation. Forms retain their own signals and experiment state."""

import math
import os
import warnings
import webbrowser
from dataclasses import dataclass
from functools import lru_cache
from html import escape
from pathlib import Path

import numpy as np
from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W
from PySide6.QtSvg import QSvgRenderer

from pydaq.open_loop_experiment import format_pid_gains
from pydaq.utils.base import get_default_desktop_path

from .presentation import DESKTOP_STYLE, numeric_format


@dataclass(frozen=True)
class Operation:
    key: str
    title: str
    group: str
    forms: tuple
    requires: tuple

    def blocked(self, resources):
        for name in self.requires:
            if not resources.get(name):
                return f"No {name} selected. Check the device and channels."
        return ""


IO = ("inputs", "outputs")
GUIDES = {
    "get": "data_acquisition",
    "send": "signal_generation",
    "step": "open_loop_experiment",
    "model": "system_identification",
    "pid": "pid_control",
    "lqr": "lqr_control",
    "ddc": "data_driven_control",
}
OPERATIONS = (
    Operation(
        "get",
        "Data Acquisition",
        "Experiments",
        ("get_ino_placeholder", "get_nidaq_placeholder"),
        ("inputs",),
    ),
    Operation(
        "send",
        "Signal Generation",
        "Experiments",
        ("send_ino_placeholder", "send_nidaq_placeholder"),
        ("outputs",),
    ),
    Operation(
        "step",
        "Open-Loop Experiment",
        "Experiments",
        ("step_ino_placeholder", "step_nidaq_placeholder"),
        IO,
    ),
    Operation(
        "model",
        "System Identification",
        "Experiments",
        ("getm_arduino_placeholder", "getm_nidaq_placeholder"),
        IO,
    ),
    Operation("pid", "PID Control", "Control", ("widget_3", "widget_4"), IO),
    Operation(
        "lqr", "LQR Control", "Control", ("lqr_arduino_placeholder", "lqr_nidaq_placeholder"), IO
    ),
    Operation(
        "ddc",
        "Data-Driven Control",
        "Control",
        ("data_driven_arduino_placeholder", "data_driven_nidaq_placeholder"),
        IO,
    ),
)


STYLE = (
    DESKTOP_STYLE
    + """
QWidget { font-size: 14px; }
QPushButton, QComboBox, QAbstractSpinBox, QLineEdit {
    border: 1px solid #526C83; border-radius: 4px; padding: 6px 9px; min-height: 20px;
}
QPushButton { font-weight: 600; }
QPushButton:focus, QComboBox:focus, QAbstractSpinBox:focus, QLineEdit:focus,
QRadioButton:focus, QCheckBox:focus { border: 2px solid #007574; }
QRadioButton, QCheckBox { padding: 5px; spacing: 6px; }
QRadioButton[segment="true"] { background: #F5F8FA; border: 1px solid #526C83; border-radius: 4px; padding: 7px; }
QRadioButton[segment="true"]:hover { background: #CBE4EA; }
QRadioButton[segment="true"]:pressed { background: #9FC9D3; }
QRadioButton[segment="true"]::indicator { width: 0; height: 0; border: none; }
QRadioButton[segment="true"]:checked { color: white; background: #005E5D; border-color: #005E5D; font-weight: bold; }
QRadioButton[segment="true"]:focus { border: 2px solid #16325F; }
QComboBox QLineEdit, QAbstractSpinBox QLineEdit { border: none; padding: 0; }


QFrame#rail, #rail QPushButton { background: #122E50; color: white; border: none; }
#rail QPushButton { text-align: left; padding: 8px 14px; font-weight: 400; }
#rail QPushButton:hover, #rail QPushButton:checked { background: #214C6A; }
#rail QPushButton:pressed { background: #0C213A; padding: 9px 13px 7px 15px; }
#rail QPushButton:focus, #rail QPushButton:checked { border-left: 4px solid #55DDD0; }
#rail QLabel { color: #B8D2DF; font-size: 11px; letter-spacing: 1px; font-weight: bold; }
#heading { font-size: 23px; font-weight: bold; }
#section { font-size: 18px; font-weight: bold; border-top: 1px solid #94A8B9; padding-top: 12px; }
#session, #session QWidget { background: #D0DFE9; }
#session { border-radius: 6px; }
#footer, #footer QStackedWidget { background: #C7D7E2; }
#footer { border-top: 1px solid #94A8B9; }
#footer QPushButton { color: white; background: #005E5D; padding: 10px 24px; }
#footer QPushButton:hover { background: #007574; }
#footer QPushButton:pressed { background: #003D40; padding: 11px 23px 9px 25px; }
#footer QPushButton:disabled { background: #546A7B; }
#footer QPushButton:focus { border: 2px solid #16325F; }
QScrollArea { border: none; }
"""
)


def symbol(path):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{path}" stroke="#DAF5F7" stroke-width="1.6" fill="none"/></svg>'
    pixmap = G.QPixmap(48, 48)
    pixmap.fill(C.Qt.transparent)
    painter = G.QPainter(pixmap)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return G.QIcon(pixmap)


ICONS = (
    "M1 12H6L9 4L14 20L17 12H23",
    "M1 12Q6 -5 12 12T23 12",
    "M2 19H11V5H22",
    "M2 20C15 20 9 4 22 4M3 14H6M17 10H20",
    "M2 5H22M2 12H22M2 19H22M7 2V8M16 9V15M10 16V22",
    "M8 3H4V21H8M16 3H20V21H16M8 9H10M14 9H16M8 15H10M14 15H16",
    "M2 18V8H7V18H12V4H17V18H22",
    "M3 18A10 10 0 1 1 21 18M12 15L17 7",
    "M5 5H19V19H5ZM9 1V5M15 1V5M9 19V23M15 19V23M1 9H5M1 15H5M19 9H23M19 15H23M9 9H15V15H9Z",
    "M4 3H20V21H4ZM9 3V21M12 8H17M12 12H17",
)


def row(*controls):
    box = W.QHBoxLayout()
    for control in controls:
        box.addWidget(control)
    return box


def preview_canvas(label):
    """A 320 × 90 canvas at the screen pixel ratio, so previews stay sharp on high-density screens."""
    ratio = label.devicePixelRatioF()
    image = G.QPixmap(round(320 * ratio), round(90 * ratio))
    image.setDevicePixelRatio(ratio)
    image.fill(G.QColor("#D0DFE9"))
    return image


def step_preview(form):
    """Draw the requested command only. No samples are acquired or simulated."""
    label = W.QLabel(objectName="stepPreview")
    label.setAlignment(C.Qt.AlignCenter)

    def refresh():
        start, end = 0, 5
        arduino = not hasattr(form, "step_range_min_in")
        if not arduino:
            start, end = form.step_range_min_in.value(), form.step_range_max_in.value()
        moment, duration = form.step_on_s_in.value(), form.sesh_dur_in.value()
        if duration <= 0 or moment >= duration:
            label.setText("Requested step outside session duration")
            label.setAccessibleName(label.text())
            return
        title = f"Requested step: {start:g} → {end:g} V at {moment:g} s"
        label.setAccessibleName(title + (" · PWM 0–255" if arduino else ""))
        image = preview_canvas(label)
        painter = G.QPainter(image)
        painter.setPen(G.QColor("#16325F"))
        painter.drawText(12, 20, title)
        right = 266 if arduino else 306
        if arduino:
            painter.drawText(273, 20, "PWM")
            painter.drawLine(right, 36, right, 72)
            painter.drawText(273, 41, "255")
            painter.drawText(273, 77, "0")
        x = round(14 + (right - 14) * moment / duration)
        y1, y2 = (72, 36) if start < end else (36, 72) if start > end else (54, 54)
        painter.setPen(G.QPen(G.QColor("#005452"), 3))
        painter.drawPolyline(
            [C.QPoint(14, y1), C.QPoint(x, y1), C.QPoint(x, y2), C.QPoint(right, y2)]
        )
        painter.end()
        label.setPixmap(image)

    for name in ("step_on_s_in", "sesh_dur_in", "step_range_min_in", "step_range_max_in"):
        if hasattr(form, name):
            getattr(form, name).valueChanged.connect(refresh)
    refresh()
    return label


def read_signal_file(path):
    """Return the samples of a signal file and no reason, or no samples and the reason."""
    path = path.strip()
    if not path:
        return None, "Select a signal file."
    try:
        stat = os.stat(path)
    except OSError:
        return None, "Signal file not found."
    return _load_signal_file(path, stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=4)
def _load_signal_file(path, mtime, size):
    # The modification time and size are part of the key, so an edited file is read again.
    try:
        with warnings.catch_warnings():
            warnings.simplefilter(
                "ignore"
            )  # NumPy warns about empty files; the reason below says it
            samples = np.loadtxt(path, dtype=float)
    except (OSError, ValueError) as exc:
        return None, f"Signal file cannot be read: {exc}"
    if samples.size == 0:
        return None, "Signal file is empty."
    if not np.all(np.isfinite(samples)):
        return None, "Signal file has values that are not finite numbers."
    samples.setflags(write=False)
    return samples, None


def update_signal_preview(label, samples, problem, *, digital=False, source_label="Signal file"):
    """Preview the waveform samples held until the next update, or show the error."""
    if problem:
        label.setText(problem)
        label.setAccessibleName(problem)
        return
    columns = samples.reshape(len(samples), -1)
    raw_low, raw_high = float(columns.min()), float(columns.max())
    if digital:
        is_binary = bool(np.all((columns == 0.0) | (columns == 5.0)))
        low, high = 0.0, 5.0
        if is_binary:
            title = f"{source_label}: {len(columns)} samples · digital 0/5 V"
        else:
            columns = np.round(np.clip(columns / 5.0, 0.0, 1.0) * 255.0) * (5.0 / 255.0)
            q_low, q_high = float(columns.min()), float(columns.max())
            title = (
                f"{source_label}: {len(columns)} samples · {q_low:.3g}–{q_high:.3g} V · PWM (0–255)"
            )
    else:
        low, high = raw_low, raw_high
        title = f"{source_label}: {len(columns)} samples, {low:.3g} to {high:.3g} V"
    label.setAccessibleName(title)
    image = preview_canvas(label)
    painter = G.QPainter(image)
    painter.setPen(G.QColor("#16325F"))
    painter.drawText(12, 20, title)
    index = np.linspace(0, len(columns) - 1, min(len(columns), 292)).round().astype(int)
    x = 14 + 292 * index / len(columns)
    for column, color in zip(columns.T, ("#005452", "#16325F", "#8A5A00", "#7A2E5C")):
        values = column[index]
        y = (
            54 - 18 * (2 * (values - low) / (high - low) - 1)
            if high > low
            else np.full(len(values), 54.0)
        )
        trace = G.QPainterPath(C.QPointF(x[0], y[0]))
        for boundary, previous, current in zip(x[1:], y, y[1:]):
            trace.lineTo(boundary, previous)
            trace.lineTo(boundary, current)
        trace.lineTo(306, y[-1])
        painter.setPen(G.QPen(G.QColor(color), 2))
        painter.drawPath(trace)
    painter.end()
    label.setPixmap(image)


def experiment(form, key):
    body = W.QWidget()
    grid = W.QGridLayout(body)
    grid.setSpacing(10)
    grid.setAlignment(C.Qt.AlignTop)

    def section(index, title):
        grid.addWidget(W.QLabel(title, objectName="section"), index, 0, 1, 2)

    def field(index, col, label, editor):
        caption = W.QLabel(label)
        caption.setBuddy(editor)
        editor.setAccessibleName(label)
        grid.addWidget(caption, index, col)
        grid.addWidget(editor, index + 1, col)

    section(0, "Analog inputs" if key == "get" else "Signal routing")
    if key == "send":
        field(1, 0, "Output channels", form.channel_combo)
    elif key == "get":
        field(1, 0, "Channels", form.channel_combo)
    else:
        field(1, 0, "Input channels", form.ai_channel_combo)
        field(1, 1, "Output channels", form.ao_channel_combo)
    if hasattr(form, "terminal_config_combo"):
        field(1 if key == "get" else 3, 1, "Terminal configuration", form.terminal_config_combo)
    if key == "model":
        field(3, 0, "Excitation", form.inp_signal_combo)
        form.config_signal_button.setText("Configure signal")
        form.system_settings_button.setText("Model settings")
        grid.addLayout(row(form.config_signal_button, form.system_settings_button), 5, 0, 1, 2)
        field(8, 0, "Start identification at (s)", form.save_time_in)
        form.save_time_in.setToolTip(
            "Earlier samples are excluded from identification but kept when saving is enabled."
        )
        form.identification_mode = W.QComboBox()
        form.identification_mode.addItem("Fixed duration", "fixed")
        form.identification_mode.addItem("Live identification", "live")
        form.identification_mode.currentIndexChanged.connect(
            lambda _=None, f=form: f.sesh_dur_in.setEnabled(
                f.identification_mode.currentData() != "live"
            )
        )
        field(12, 0, "Mode", form.identification_mode)
        form.offline_selection = W.QCheckBox("Automatic model selection", body)
        form.offline_selection.setToolTip(
            "Compare models after acquisition and reserve separate data for testing."
        )
        form.offline_selection.hide()
        form.pareto_setup = None
        form.multiobjective = W.QCheckBox("Multiobjective identification")
        form.configure_pareto = configure = W.QPushButton("Pareto settings…", enabled=False)
        configure.hide()

        def ensure_default_pareto(checked):
            if checked and form.pareto_setup is None:
                from ..utils.static_identification import StaticSweepSettings
                from .multiobjective_identification import ParetoSetup

                form.pareto_setup = ParetoSetup(
                    curve=None,
                    method="ails",
                    count=10,
                    gain=False,
                    preview_count=5,
                    sweep=StaticSweepSettings(),
                )
                form.multiobjective.setToolTip("AILS · Automatic static curve")
                if hasattr(form, "pareto_changed"):
                    form.pareto_changed()

        form.multiobjective.toggled.connect(ensure_default_pareto)
        form.multiobjective.toggled.connect(configure.setEnabled)
        form.multiobjective.toggled.connect(configure.setVisible)
        form.multiobjective.toggled.connect(form.offline_selection.setDisabled)

        def set_up_pareto():
            from .multiobjective_identification import configure_pareto

            try:
                applied = identification_excitation_range(form)
            except ValueError:
                applied = None
            setup = configure_pareto(
                form.pareto_setup,
                body.window(),
                excitation_range=applied,
                arduino=not hasattr(form, "terminal_config_combo"),
            )
            if setup is not None:
                form.pareto_setup = setup
                form.multiobjective.setToolTip(
                    f"{setup.method.upper()} · {setup.source} static curve"
                )
                form.pareto_changed()

        configure.clicked.connect(set_up_pareto)
        form.run_static_sweep = W.QPushButton("Static sweep only", enabled=False)
        form.run_static_sweep.hide()
        grid.addLayout(row(form.multiobjective, configure, form.run_static_sweep), 11, 0, 1, 2)
    if key == "step":
        if hasattr(form, "signal_source_combo"):
            field(3, 0, "Input signal", form.signal_source_combo)
        if hasattr(form, "step_range_min_in"):
            field(5, 0, "Initial voltage (V)", form.step_range_min_in)
            field(5, 1, "Final voltage (V)", form.step_range_max_in)
        form.step_time_label = W.QLabel("Step time (s)")
        grid.addWidget(form.step_time_label, 10, 0)
        grid.addWidget(form.step_on_s_in, 10, 1)
        if hasattr(form, "stimulus_file_edit"):
            grid.addLayout(row(form.stimulus_file_edit, form.stimulus_file_browse), 10, 0, 1, 2)
            form.signal_summary_label.setStyleSheet(
                "color: #334C62; padding: 4px 8px; background: #EAF1F6; border-radius: 4px;"
            )
            grid.addLayout(row(form.signal_summary_label, form.signal_config_button), 10, 0, 1, 2)
        form.pid_label = W.QLabel("Estimate PID parameters")
        grid.addWidget(form.pid_label, 11, 0)
        grid.addLayout(row(form.yes_pid_radio, form.no_pid_radio, form.PID_comboBox), 11, 1)
        form.step_preview_label = step_preview(form)
        grid.addWidget(form.step_preview_label, 12, 0, 1, 2)
        form.open_loop_preview = W.QLabel(objectName="openLoopPreview")
        form.open_loop_preview.setAlignment(C.Qt.AlignCenter)
        form.open_loop_preview.hide()
        grid.addWidget(form.open_loop_preview, 12, 0, 1, 2)
    if key == "send" and hasattr(form, "signal_source_combo"):
        field(1, 1, "Signal source", form.signal_source_combo)
    if key == "send" and hasattr(form, "out_range_min_in"):
        field(3, 0, "Minimum voltage (V)", form.out_range_min_in)
        field(3, 1, "Maximum voltage (V)", form.out_range_max_in)
    section(7, "Sampling")
    field(8, 1 if key == "model" else 0, "Sample period (s)", form.Ts_in)
    if key == "send" and hasattr(form, "signal_duration_in"):
        dur_label = W.QLabel("Session duration (s)")
        form.signal_duration_label = dur_label
        grid.addWidget(dur_label, 8, 1)
        grid.addWidget(form.signal_duration_in, 9, 1)
    elif key != "send":
        field(12 if key == "model" else 8, 1, "Session duration (s)", form.sesh_dur_in)
    if key in ("get", "step", "model") and not hasattr(form, "terminal_config_combo"):
        form.adc_profile = W.QComboBox()
        form.adc_profile.addItem("Maximum precision", "precision")
        form.adc_profile.addItem("Maximum performance", "performance")
        form.adc_profile.setToolTip(
            "Performance uses a faster ADC clock and may reduce effective resolution."
        )
        field(1 if key == "get" else 3, 1, "ADC profile · PYDAQ4", form.adc_profile)
    if key == "get":
        grid.addWidget(W.QLabel("Digital filter"), 10, 0)
        off = form.no_radio if hasattr(form, "no_radio") else form.No_radio
        off.setText("Off")
        form.yes_radio.setText("Configure…")

        grid.addLayout(row(off, form.yes_radio), 10, 1)
    if key == "send":
        form.signal_section_label = W.QLabel("Signal file", objectName="section")
        grid.addWidget(form.signal_section_label, 14, 0, 1, 2)
    else:
        section(14, "Output")
    grid.addWidget(W.QLabel("Plot data"), 15, 0)
    grid.addLayout(row(form.yes_rt_plot_radio, form.yes_ate_plot_radio, form.no_plot_radio), 15, 1)
    if key == "send":
        form.save_timestamps = W.QCheckBox("Save time.dat", checked=True)
        grid.addWidget(form.save_timestamps, 16, 1)
    else:
        grid.addWidget(W.QLabel("Save data"), 16, 0)
        grid.addLayout(row(form.yes_save_radio, form.no_save_radio), 16, 1)
    form.path_folder_browse.setText("Browse")
    form.path_line_edit.setAccessibleName("Signal file" if key == "send" else "Save folder")
    grid.addLayout(row(form.path_line_edit, form.path_folder_browse), 17, 0, 1, 2)
    if key == "send" and hasattr(form, "signal_config_button"):
        form.signal_summary_label.setStyleSheet(
            "color: #334C62; padding: 4px 8px; background: #EAF1F6; border-radius: 4px;"
        )
        grid.addLayout(row(form.signal_summary_label, form.signal_config_button), 17, 0, 1, 2)
    grid.addWidget(form.label_warning, 18, 0, 1, 2)
    if key == "send":
        form.signal_preview = W.QLabel(objectName="signalPreview")
        form.signal_preview.setAlignment(C.Qt.AlignCenter)
        grid.addWidget(form.signal_preview, 19, 0, 1, 2)
    for button in (form.yes_rt_plot_radio, form.yes_ate_plot_radio, form.no_plot_radio):
        button.setProperty("segment", True)
    form.yes_rt_plot_radio.setText("Real time")
    form.no_plot_radio.setText("Off")
    return body


# Control forms keep their generated labels; these give them the experiment names.
CONTROL_LABELS = {
    "AI channels": "Input channels",
    "AO channels": "Output channels",
    "Sampling period (s)": "Sample period (s)",
    "Terminal config.": "Terminal configuration",
    "Terminal Config.": "Terminal configuration",
    "Real Time": "Real time",
    "Path": "Save folder",
    "Reference State": "Reference state",
    "num_M": "Numerator",
    "den_M": "Denominator",
    "l": "Instrument length",
    "State Error (e)": "State error (e)",
    "Control Effort (u)": "Control effort (u)",
}


def segmented(*buttons):
    for button in buttons:
        button.setProperty("segment", True)


def ddc_details(layout, identifier, title):
    """Show a compact section with its existing editors kept in place below it."""
    section = W.QWidget()
    stack = W.QVBoxLayout(section)
    stack.setContentsMargins(0, 0, 0, 0)
    stack.setSpacing(5)
    toggle = W.QToolButton(objectName=f"ddc{identifier}Toggle", text=title, checkable=True)
    toggle.setToolButtonStyle(C.Qt.ToolButtonTextBesideIcon)
    toggle.setArrowType(C.Qt.RightArrow)
    toggle.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Fixed)
    stack.addWidget(toggle)
    preview = W.QLabel(objectName=f"ddc{identifier}Model", wordWrap=True, textFormat=C.Qt.RichText)
    preview.setContentsMargins(26, 0, 0, 5)
    stack.addWidget(preview)
    body = W.QWidget()
    fields = W.QVBoxLayout(body)
    fields.setContentsMargins(26, 6, 0, 10)
    fields.setSpacing(8)
    stack.addWidget(body)
    body.hide()
    toggle.toggled.connect(body.setVisible)
    toggle.toggled.connect(
        lambda expanded: toggle.setArrowType(C.Qt.DownArrow if expanded else C.Qt.RightArrow)
    )
    layout.addWidget(section)
    return section, toggle, preview, fields


def ddc_fields(layout, pairs):
    grid = W.QFormLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(16)
    grid.setVerticalSpacing(6)
    grid.setFieldGrowthPolicy(W.QFormLayout.ExpandingFieldsGrow)
    grid.setRowWrapPolicy(W.QFormLayout.WrapLongRows)
    for label, field in pairs:
        grid.addRow(label, field)
    layout.addLayout(grid)


def ddc_form(form, ni):
    """Arrange the original DDC widgets without replacing their connections or state."""
    host = form.label_simulate.parentWidget()
    grid = host.layout()
    original = [grid.takeAt(0).widget() for _ in range(grid.count())]
    page = W.QWidget(objectName="ddcForm")
    page.setStyleSheet("""
        #ddcForm QToolButton { text-align: left; padding: 6px 3px; color: #16325F;
                                border: 1px solid transparent; border-top-color: #94A8B9;
                                font-size: 16px; font-weight: 600; }
        #ddcForm QToolButton:hover { background: #D0DFE9; }
        #ddcForm QToolButton:focus { border-color: #007574; }
        #ddcPlantModel, #ddcDesignModel, #ddcFilesModel { color: #334C62; }
    """)
    layout = W.QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 10)
    layout.setSpacing(9)
    layout.addWidget(W.QLabel("Session", objectName="section"))
    session = [
        (form.label_simulate, form.widget_simulate),
        (form.label_setpoint, form.widget_setpoint),
        (form.label_periody, form.widget_period),
        (form.label_ai_channel, form.widget_ai_channel),
        (form.label_ao_channel, form.widget_ao_channel),
    ]
    if ni:
        session.insert(3, (form.label_terminal, form.widget_terminal_config))
    recording = [(form.label_save, form.widget_save), (form.label_path, form.widget_path)]
    label_width = max(label.sizeHint().width() for label, _ in session + recording)
    for label, _ in session + recording:
        label.setMinimumWidth(label_width)
    form.label_setpoint.setBuddy(form.doubleSpinBox_setpoint)
    form.label_periody.setBuddy(form.doubleSpinBox_period)
    ddc_fields(layout, session)

    form.ddc_issue = W.QLabel(objectName="ddcCoefficientIssue", wordWrap=True)
    form.ddc_issue.setTextInteractionFlags(
        C.Qt.LinksAccessibleByMouse | C.Qt.LinksAccessibleByKeyboard
    )
    layout.addWidget(form.ddc_issue)
    form.ddc_issue.hide()

    plant, plant_toggle, form.ddc_plant_model, plant_fields = ddc_details(
        layout, "Plant", "Simulated plant"
    )
    form.label_system_equation.setText("Plant coefficients")
    form.label_system_equation.setToolTip("Discrete-time transfer function G(z)")
    plant_fields.addWidget(form.label_system_equation)
    plant_fields.addWidget(form.widget_polynomial)
    form.yes_simulate_radio.toggled.connect(plant.setVisible)
    plant.setVisible(form.yes_simulate_radio.isChecked())

    layout.addWidget(W.QLabel("Recording", objectName="section"))
    form.label_path.setBuddy(form.path_line_edit)
    ddc_fields(layout, recording)

    _, design_toggle, form.ddc_design_model, design_fields = ddc_details(
        layout, "Design", "Controller design"
    )
    form.label_reference_model.setText("Reference model M(z)")
    form.label_beta.setText("Controller basis β")
    form.label_beta.setToolTip(form.label_i_beta.toolTip())
    beta = form.plainTextEdit_beta
    basis_row = beta.layout().takeAt(0).layout()
    basis_dimensions = W.QGridLayout()
    basis_dimensions.setContentsMargins(0, 0, 0, 0)
    basis_dimensions.setVerticalSpacing(3)
    for column in range(3):
        label, spin = (basis_row.takeAt(0).widget() for _ in range(2))
        label.setBuddy(spin)
        label.setWordWrap(True)
        basis_dimensions.addWidget(label, 0, column)
        basis_dimensions.addWidget(spin, 1, column, C.Qt.AlignLeft)
    basis_dimensions.setColumnStretch(3, 1)
    beta.layout().insertLayout(0, basis_dimensions)
    basis_row.deleteLater()
    for label, editor in (
        (form.label_reference_model, form.widget_reference_model),
        (form.label_beta, beta),
    ):
        design_fields.addWidget(label)
        design_fields.addWidget(editor)
    form.label_l.setBuddy(form.spinBox_l)
    ddc_fields(design_fields, [(form.label_l, form.widget_l)])

    _, files_toggle, form.ddc_files_model, file_fields = ddc_details(
        layout, "Files", "Estimate from recorded data"
    )
    form.label_data_files.setText("NCbT data files")
    file_fields.addWidget(form.label_data_files)
    for signal, description in (
        ("u", "Plant input"),
        ("y", "Measured output"),
        ("r", "Reference"),
        ("t", "Sample times"),
    ):
        label = getattr(form, f"label_{signal}_data")
        label.setText(f"{signal} · {description}")
        label.setBuddy(getattr(form, f"lineEdit_{signal}_data_path"))
    file_fields.addWidget(form.widget_data_files)
    file_fields.addWidget(form.pushButton_confirm, alignment=C.Qt.AlignLeft)
    form.label_rho.setText("Estimation result ρ")
    form.label_rho.setBuddy(form.plainTextEdit_rho)
    form.plainTextEdit_rho.setAccessibleName(form.label_rho.text())
    file_fields.addWidget(form.label_rho)
    file_fields.addWidget(form.plainTextEdit_rho)

    form.ddc_coefficient_groups = (
        (design_toggle, form.plainTextEdit_beta.num_table, form.plainTextEdit_beta.beta),
        (design_toggle, form.lineEdit_num_M.table, form.lineEdit_num_M.values),
        (design_toggle, form.lineEdit_den_M.table, form.lineEdit_den_M.values),
        (plant_toggle, form.lineEdit_numerator.table, form.lineEdit_numerator.values),
        (plant_toggle, form.lineEdit_denominator.table, form.lineEdit_denominator.values),
    )

    def review_coefficients(_link):
        toggle, table = form.ddc_review_target
        toggle.setChecked(True)
        table.setFocus()
        scroll = form.parentWidget().parentWidget()
        C.QTimer.singleShot(0, lambda: scroll.ensureWidgetVisible(table))

    form.ddc_issue.linkActivated.connect(review_coefficients)
    layout.addStretch()
    grid.addWidget(page, 0, 0, 1, -1)
    parked = W.QWidget(host)
    parked.hide()  # Obsolete placeholders still referenced by the generated forms.
    for widget in original:
        if widget is not None and widget.parentWidget() is host:
            widget.setParent(parked)
    primary = [
        form.no_simulate_radio,
        form.yes_simulate_radio,
        form.doubleSpinBox_setpoint,
        form.comboBox_setpoint,
        form.doubleSpinBox_period,
    ]
    if ni:
        primary.append(form.terminal_config_combo)
    primary.extend(
        [
            form.ai_channel_combo,
            form.ao_channel_combo,
            form.ddc_issue,
            plant_toggle,
            form.lineEdit_numerator.size_spin,
            form.lineEdit_numerator.table,
            form.lineEdit_denominator.size_spin,
            form.lineEdit_denominator.table,
            form.yes_save_radio,
            form.no_save_radio,
            form.path_line_edit,
            form.path_folder_browse,
            design_toggle,
            form.lineEdit_num_M.size_spin,
            form.lineEdit_num_M.table,
            form.lineEdit_den_M.size_spin,
            form.lineEdit_den_M.table,
        ]
    )
    primary.extend(
        [
            beta.rows_spin,
            beta.num_cols_spin,
            beta.den_cols_spin,
            beta.num_table,
            beta.den_table,
            form.spinBox_l,
            files_toggle,
        ]
    )
    for signal in "uyrt":
        primary.extend(
            [
                getattr(form, f"lineEdit_{signal}_data_path"),
                getattr(form, f"pushButton_load_{signal}"),
            ]
        )
    primary.extend([form.pushButton_confirm, form.plainTextEdit_rho])
    for first, second in zip(primary, primary[1:]):
        W.QWidget.setTabOrder(first, second)
    return form


def ddc_transfer(name, numerator, denominator):
    """Render a compact preview of the existing z-inverse coefficient tables."""

    def polynomial(values):
        terms = []
        for power, value in enumerate(values):
            if not value:
                continue
            sign = ("− " if value < 0 else "+ ") if terms else ("−" if value < 0 else "")
            factor = "" if power and abs(value) == 1 else f"{abs(value):g}"
            delay = f"z<sup>−{power}</sup>" if power else ""
            terms.append(sign + factor + delay)
        return " ".join(terms) or "0"

    try:
        num, den = numerator.values(), denominator.values()
    except ValueError:
        return f"{name} · Check coefficients"
    if max(len(num), len(den)) > 8:
        return f"{name} · {len(num)} numerator and {len(den)} denominator coefficients"
    top, bottom = polynomial(num), polynomial(den)
    return f"{name} = ({top}) / ({bottom})"


def control_form(form, key, ni):
    """Keep generated field groups together so mode changes retain their behavior."""
    for group in form.findChildren(W.QWidget):
        if group.layout() and group.objectName().startswith("widget"):
            group.layout().setContentsMargins(2, 3, 2, 3)
            group.layout().setSpacing(8)
        if isinstance(group, W.QFrame) and group.frameShape() == W.QFrame.VLine:
            group.hide()
    for button in form.findChildren(W.QPushButton):
        if button.text().strip() == "BROWSE":
            button.setText("Browse")
    for widget in (
        form.findChildren(W.QLabel)
        + form.findChildren(W.QRadioButton)
        + form.findChildren(W.QCheckBox)
    ):
        text = widget.text().strip()
        if text and not text.startswith("<"):
            text = text.rstrip(":?").strip()
            widget.setText(CONTROL_LABELS.get(text, text))
    form.label_simulate.setText("Mode")
    form.label_simulate.setBuddy(form.no_simulate_radio)
    form.no_simulate_radio.setText("Hardware")
    form.yes_simulate_radio.setText("Simulation")
    segmented(form.no_simulate_radio, form.yes_simulate_radio)
    # Hardware comes first, as in the session frame.
    modes = form.yes_simulate_radio.parentWidget().layout()
    if isinstance(modes, W.QGridLayout):
        first = modes.getItemPosition(modes.indexOf(form.yes_simulate_radio))
        second = modes.getItemPosition(modes.indexOf(form.no_simulate_radio))
        modes.addWidget(form.no_simulate_radio, *first)
        modes.addWidget(form.yes_simulate_radio, *second)
    else:
        modes.insertWidget(modes.indexOf(form.yes_simulate_radio), form.no_simulate_radio)
    form.label_ai_channel.setBuddy(form.ai_channel_combo)
    form.label_ao_channel.setBuddy(form.ao_channel_combo)
    form.path_line_edit.setAccessibleName("Save folder")
    if key == "lqr":
        form.insert_matrices.setText("Edit matrices")
        caption = form.label_10 if ni else form.label_14
        caption.setText("System and LQR matrices")
        caption.setBuddy(form.insert_matrices)
        form.Ts_in.setAccessibleName("Sample period (s)")
        form.sesh_dur_in.setAccessibleName("Session duration (s)")
        form.no_plot_radio.setText("Off")
        segmented(form.yes_rt_plot_radio, form.yes_ate_plot_radio, form.no_plot_radio)
    else:
        form.doubleSpinBox_period.setAccessibleName("Sample period (s)")
        form.doubleSpinBox_setpoint.setAccessibleName("Setpoint")
        if key == "pid":
            form.label_type.setText("Controller type")
            form.label_type.setBuddy(form.comboBox_type)
            for gain in ("kp", "ki", "kd"):
                getattr(form, "label_" + gain).setBuddy(getattr(form, "doubleSpinBox_" + gain))
        else:
            form.pushButton_confirm.setText("Estimate controller")
    if key == "ddc":
        return ddc_form(form, ni)
    grid = form.label_simulate.parentWidget().layout()
    sections = {0: "Operating mode"}
    if key == "lqr":
        sections.update(
            {5 if ni else 6: "System and reference", 9 if ni else 10: "Plot and recording"}
        )
    else:
        sections[7 if ni else 6] = "Reference and timing"
        sections[12 if ni else 10] = "Controller gains"
        sections[grid.getItemPosition(grid.indexOf(form.label_save))[0]] = "Recording"

    rows = []
    for start, title in sorted(sections.items()):
        if key == "pid" and title == "Recording":
            form.layout().removeWidget(form.frame_equation)
            form.frame_equation.setMinimumSize(0, 0)
            rows.append((start, form.frame_equation))
        rows.append((start, W.QLabel(title, objectName="section")))

    for index in reversed(range(grid.count())):
        r, col, height, width = grid.getItemPosition(index)
        item = grid.takeAt(index)
        grid.addItem(
            item, r + sum(start <= r for start, _ in rows), col, height, width, item.alignment()
        )
    for offset, (start, widget) in enumerate(rows):
        grid.addWidget(widget, start + offset, 0, 1, -1)
    if key == "lqr":
        # As in the experiments, the timing warning closes the form instead of splitting the plot choices.
        grid.addWidget(form.label_warning, grid.rowCount(), 0, 1, -1)
        edit = W.QPushButton("Edit reference…", objectName="editReference")
        edit.setEnabled(form.yes_reference_radio.isChecked())
        edit.clicked.connect(form.openReferenceWindow)
        form.yes_reference_radio.toggled.connect(edit.setEnabled)
        options = form.yes_reference_radio.parentWidget().layout()
        if isinstance(options, W.QGridLayout):
            r, c, _, _ = options.getItemPosition(options.indexOf(form.no_reference_radio))
            options.addWidget(edit, r, c + 1)
        else:
            options.addWidget(edit)
    return form


def _identification_samples(f):
    """Return the planned split, a setup error and any acquisition-only notice."""
    from ..utils.excitation import excitation_split, prepare_excitation
    from ..utils.prbs_design import excitation_padding, identification_reserve
    from ..utils.timing import sample_count

    period = f.Ts_in.value()
    if period <= 0:
        return None, "Sample period must be greater than 0 s.", None
    kind = f.excitation_combo.currentData()
    mode = getattr(f, "identification_mode", None)
    live = mode is not None and mode.currentData() == "live"
    three_way = not live and any(
        getattr(f, name, None) and getattr(f, name).isChecked()
        for name in ("offline_selection", "multiobjective")
    )
    lag = max(f.inp_lag, f.out_lag) if three_way else None

    def planned(start, end, block):
        from ..utils.offline_identification import plan_partition

        try:
            return plan_partition(start, end, block, lag).counts, None, None
        except ValueError as exc:
            return None, str(exc), None

    if kind != "prbs":
        if kind not in f.excitation_settings:
            return None, "Configure the selected excitation.", None
        arduino = not hasattr(f, "terminal_config_combo")
        if arduino:
            period = round(period * 1e6) / 1e6
            if period == 0:
                return None, "Increase the sample period to fit the Arduino timer.", None
        duration, start, percent = f.sesh_dur_in.value(), f.save_time_in.value(), f.perc_value
        bounds = (0, 5) if arduino else (f.prbs_low, f.prbs_high)
        params = f.excitation_settings[kind]
        key = (kind, live, period, duration, start, percent, bounds, repr(params), lag)
        cached = getattr(f, "_identification_preview", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        try:
            prefix, suffix = excitation_padding(start, period, arduino=arduino, live=live)
            wave = prepare_excitation(
                kind,
                period,
                duration,
                params,
                bounds,
                prefix=prefix,
                suffix=suffix,
                pwm="floor" if arduino else None,
            )
        except ValueError as error:
            result = None, str(error), None
        else:
            if live:
                result = None, None, None
                f._identification_preview = key, result
                return result
            values = wave.applied[: len(wave.values) - suffix]
            try:
                split, end = excitation_split(
                    values, prefix, percent, block_samples=wave.block_samples
                )
                result = (
                    planned(prefix, end, wave.block_samples)
                    if three_way
                    else ((split - prefix, end - split), None, None)
                )
            except ValueError as error:
                result = None, str(error), None
        f._identification_preview = key, result
        return result
    if getattr(f, "automatic_prbs", False):
        duration = f.sesh_dur_in.value()
        if duration / period < 50:
            return (
                None,
                "The step needs at least 50 sample intervals. Increase the session duration.",
                None,
            )
        return (
            None,
            None,
            f"Automatic PRBS   Up to {duration:g} s for the step and {duration:g} s for PRBS",
        )
    if live:
        return None, None, None
    arduino = not hasattr(f, "terminal_config_combo")
    count = max(0, sample_count(f.sesh_dur_in.value(), period) - (2 if arduino else 0))
    first = min(
        count, max(0, identification_reserve(f.save_time_in.value(), period) - int(arduino))
    )
    if three_way:
        from ..utils.signals import prbs_period_samples

        return planned(first, count, prbs_period_samples(f.signal_bits, f.signal_var_tb))
    split = math.floor(count - count * f.perc_value / 100)
    return (split - first, count - split), None, None


def identification_excitation_range(f):
    """Use applied waveform extrema instead of the device's full output range."""
    from ..utils.excitation import prepare_excitation
    from ..utils.prbs_design import excitation_padding

    arduino = not hasattr(f, "terminal_config_combo")
    kind = f.excitation_combo.currentData()
    if kind == "prbs":
        levels = f.prbs_low, f.prbs_high
        return tuple(int(value / 5 * 255) * 5 / 255 for value in levels) if arduino else levels
    if kind not in f.excitation_settings:
        raise ValueError("Configure the selected excitation.")
    period = f.Ts_in.value()
    if arduino:
        period = round(period * 1e6) / 1e6
    if period <= 0:
        raise ValueError("Sample period must be greater than 0 s.")
    live = f.identification_mode.currentData() == "live"
    duration, warmup = f.sesh_dur_in.value(), f.save_time_in.value()
    bounds = (0, 5) if arduino else (f.prbs_low, f.prbs_high)
    params = f.excitation_settings[kind]
    key = kind, live, period, duration, warmup, bounds, repr(params)
    cached = getattr(f, "_pareto_excitation_range", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    prefix, suffix = excitation_padding(warmup, period, arduino=arduino, live=live)
    wave = prepare_excitation(
        kind,
        period,
        duration,
        params,
        bounds,
        prefix=prefix,
        suffix=suffix,
        pwm="floor" if arduino else None,
    )
    applied = wave.applied
    result = float(applied.min()), float(applied.max())
    f._pareto_excitation_range = key, result
    return result


def identification_split_problem(f):
    """Explain a setup that would leave too few samples for the configured model."""
    from ..utils.identification import (
        ORDER_SELECTION_METHODS,
        criterion_sample_issue,
        fourier_keywords,
        multiobjective_version_issue,
        regressor_count,
    )

    multiobjective = getattr(f, "multiobjective", None) and f.multiobjective.isChecked()
    options = getattr(f, "identification_options", {})
    if multiobjective or options.get("selection_method") == "merr":
        if issue := multiobjective_version_issue():
            return issue
    if multiobjective:
        from ..utils.static_identification import static_range_issue

        if f.pareto_setup is None:
            return "Configure the static curve in Pareto settings."
        try:
            applied = identification_excitation_range(f)
        except ValueError as exc:
            return str(exc)
        bounds = f.pareto_setup.input_range(arduino=not hasattr(f, "terminal_config_combo"))
        if issue := static_range_issue(bounds, applied):
            return issue
    if getattr(f, "identification_mode", None) and f.identification_mode.currentData() == "live":
        if not multiobjective and options.get("selection_method", "frols") not in {"frols", "aols"}:
            return "Select FROLS or AOLS for live identification."
        if not getattr(f, "automatic_prbs", False) or f.excitation_combo.currentData() != "prbs":
            if f.excitation_combo.currentData() != "prbs":
                _, error, _ = _identification_samples(f)
                return error
            return None
    counts, error, _ = _identification_samples(f)
    if error or counts is None:
        return error
    training, validation = counts[:2]
    if len(counts) == 3 and not multiobjective:
        return None
    lag = max(f.out_lag, f.inp_lag)
    if training <= lag or validation < lag + 2:
        return (
            f"{max(training, 0)} samples for training and {validation} for validation: allow more than {lag} "
            f"training and at least {lag + 2} validation samples. Lengthen the session, start identification earlier or change the validation share."
        )
    if multiobjective:
        from ..utils.multiobjective_identification import pareto_settings

        options = pareto_settings(options, f.pareto_setup.method)
    fourier = None
    if options.get("basis") == "fourier":
        fourier = fourier_keywords(
            options["fourier_harmonics"], options["fourier_period"], options["fourier_ensemble"]
        )
    candidates = regressor_count(
        f.inp_lag,
        f.out_lag,
        f.degree,
        fourier,
        basis=options.get("basis", "polynomial"),
        basis_options=options.get("basis_options"),
    )
    if options.get("selection_method") == "aols":
        usable = min(candidates, training - lag)
        if max(options["aols_terms"], options["aols_group_size"]) > usable:
            return f"AOLS can use at most {usable} terms here. Lengthen the session or lower the AOLS term or group limit."
        return None
    if options.get("selection_method", "frols") in ORDER_SELECTION_METHODS:
        return criterion_sample_issue(
            options.get("information_criterion", "aic"),
            training,
            lag,
            min(candidates, f.num_info_val),
            options.get("apress_lambda", 1.0),
        )
    return None


def timing_quality(result):
    """Summarize how well the board kept time, or None for a simulated session."""
    board, ni = getattr(result, "timing", None), getattr(result, "ni_timing", None)
    if board is not None and hasattr(board, "parser"):
        p = board.parser
        counts = [
            (p.dropped_frames, "dropped"),
            (p.late_outputs, "late output"),
            (p.timeouts, "timeout"),
            (p.checksum_errors, "CRC error"),
            (p.rejected, "rejected frame"),
            (p.overflow, "full queue"),
            (board.overruns, "host overrun"),
        ]
        flags = [
            (not board.complete, "incomplete"),
            (not board.regular, "irregular"),
            (not getattr(board, "confirmed", True), "outputs not confirmed"),
        ]
    elif ni is not None:
        counts = [(ni.dropped, "dropped"), (ni.host_overruns, "host overrun")]
        flags = [
            (ni.error, f"error: {ni.error}"),
            (not ni.paired, "input and output not synchronized"),
        ]
    else:
        return None
    issues = [
        f"{n} {label}{'s' if n > 1 and label != 'dropped' else ''}" for n, label in counts if n
    ]
    return " · ".join(issues + [label for on, label in flags if on]) or "Valid"


def session_report(result, *, arduino_step=False):
    """Lines for the end-of-session notice: where the data went, timing quality and tuning results."""
    lines = [
        f"Ziegler–Nichols {channel}   {format_pid_gains(*gains)}"
        for channel, gains in (getattr(result, "pid_parameters", None) or {}).items()
    ]
    if getattr(result, "automatic_prbs", False) and result.prbs_selection:
        selection = result.prbs_selection
        design = selection.plan
        lines.extend(
            (
                f"Automatic PRBS   τ {selection.tau:.4g} s / settling {selection.settling_time:.4g} s",
                f"{design.bits} bits / {design.samples_per_bit} samples per bit / {design.duration:g} s",
            )
        )
    save = getattr(result, "save", None)
    if hasattr(result, "saved_time_file"):
        if result.saved_time_file is not None:
            lines.append(f"Saved to {result.saved_time_file}")
        elif result.time_save_error:
            lines.append(f"Could not save time.dat   /   {result.time_save_error}")
    elif arduino_step:
        if result.arduino_step_saved:
            lines.append(f"Saved to {result.path}")
        elif result.arduino_step_save_error:
            lines.append(f"Save incomplete   /   {result.arduino_step_save_error}")
        elif save or not any(result.time_var.values()):
            lines.append("No data saved")
        else:
            lines.append("Data in memory only")
    elif save and getattr(result, "save_errors", None):
        lines.append("Save incomplete   /   " + " · ".join(result.save_errors))
    elif save is not None:
        lines.append(f"Saved to {result.path}" if save else "Data in memory only")
    timing = timing_quality(result)
    if timing:
        lines.append("Timing   " + timing)
    tuning_notice = getattr(result, "pid_tuning_notice", None)
    if tuning_notice:
        lines.append(tuning_notice)
    return lines


def reference_model_check(numerator, denominator):
    """Flag a reference model M(q) the loop cannot follow: unstable, or with a DC gain away from 1."""
    try:
        num, den = np.asarray(numerator.values(), float), np.asarray(denominator.values(), float)
    except ValueError:
        return "Reference model   Check M(q)"
    if not np.all(np.abs(np.roots(den)) < 1):
        return "Reference model   Unstable M(q): a pole lies outside the unit circle"
    gain = num.sum() / den.sum()
    if abs(gain - 1) > 0.05:
        return f"Reference model   M(1) = {gain:.3g}: the output settles away from the reference"
    return f"Reference model   Stable, M(1) = {gain:.3g}"


def filter_description(settings):
    """One line naming the applied filter design, or a prompt while none is applied."""
    if not settings:
        return "Configure"
    iir = "_iir" if settings["filter"] == "IIR" else ""
    kind = settings["type" + iir]
    if kind.startswith("band"):
        cutoff = f"{settings['Fc1' + iir]}–{settings['Fc2' + iir]} Hz"
    else:
        cutoff = f"{settings['Cutoff' + iir]} Hz"
    return (
        f"{settings['filter']} {settings['design' + iir]} {kind} · "
        f"order {settings['numtaps' + (iir or '_fir')]} · {cutoff}"
    )


class Workbench(C.QObject):
    def __init__(self, window):
        super().__init__(window)
        self.body = W.QWidget()
        self.window = window
        self.notice = None
        window.setLocale(C.QLocale.c())
        window.setCentralWidget(self.body)
        window.resize(1360, 800)
        self.body.setStyleSheet(STYLE)
        layout = W.QGridLayout(self.body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        rail = W.QFrame(objectName="rail")
        nav = W.QVBoxLayout(rail)
        nav.setContentsMargins(14, 16, 14, 16)
        logo = window.logo
        logo.setIconSize(C.QSize(142, 54))
        logo.setAccessibleName("PYDAQ website")
        nav.addWidget(logo)
        self.buttons = W.QButtonGroup(self)
        group = None
        for index, op in enumerate(OPERATIONS):
            if group != op.group:
                group = op.group
                nav.addSpacing(14)
                nav.addWidget(W.QLabel("   " + group.upper()))
            button = W.QPushButton(op.title, checkable=True)
            button.setIcon(symbol(ICONS[index]))
            self.buttons.addButton(button, index)
            nav.addWidget(button)
        nav.addSpacing(14)
        nav.addWidget(W.QLabel("   TOOLS"))
        tools = (
            ("Performance Benchmark", self.benchmark),
            ("Hardware Setup", self.setup),
            ("Documentation", window.open_pydaq_website),
        )
        for icon, (title, callback) in zip(ICONS[7:], tools):
            button = W.QPushButton(symbol(icon), title)
            button.clicked.connect(callback)
            nav.addWidget(button)
        nav.addStretch()
        self.rail = W.QScrollArea()
        self.rail.setWidgetResizable(True)
        self.rail.setWidget(rail)
        layout.addWidget(self.rail, 0, 0, 3, 1)
        self.heading = W.QLabel(objectName="heading")
        self.family = W.QComboBox()
        self.family.addItems(["Arduino", "NI-DAQ"])
        self.family.setAccessibleName("Device family")
        self.devices = W.QStackedWidget()
        self.actions = W.QStackedWidget()
        self.forms = W.QStackedWidget()
        self.session = W.QFrame(objectName="session")
        self.session.setFixedWidth(310)
        session_layout = self.session_layout = W.QVBoxLayout(self.session)
        session_layout.setContentsMargins(18, 20, 18, 18)
        scroll = W.QScrollArea()
        scroll.setWidgetResizable(True)
        self.summary = W.QLabel(objectName="summary")
        self.summary.setWordWrap(True)
        self.summary.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        self.summary.setAlignment(C.Qt.AlignTop)
        scroll.setWidget(self.summary)
        session_layout.addWidget(scroll, 1)
        self._arduino_combo = window.get_ino_placeholder.device_combo
        self.verified_port = None
        self._precheck_enabled = False
        self._firmware_checks = {}
        self._port_boards = {}
        self._applied_arduino_board = object()
        self._firmware_worker = None
        self._close_after_precheck = False
        self._precheck_timer = C.QTimer(self, singleShot=True)
        self._precheck_timer.timeout.connect(self._start_firmware_precheck)
        self.board_setup = W.QPushButton()
        self.board_setup.clicked.connect(self.setup)
        self.board_setup.setMinimumHeight(32)
        session_layout.addWidget(self.board_setup)
        self.status = W.QLabel()
        self.status.setTextFormat(C.Qt.PlainText)
        self.status.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        self.status.setWordWrap(True)
        self.help_button = W.QPushButton("Help")
        self.help_button.setToolTip("Open the guide for this operation and board")
        self.help_button.clicked.connect(self.help)
        header = self.header = row(self.heading, self.family, self.devices, self.help_button)
        header.setSpacing(10)
        header.setStretch(0, 1)
        header.setContentsMargins(24, 16, 24, 16)
        layout.addLayout(header, 0, 1)
        content = row(self.forms, self.session)
        content.setSpacing(22)
        content.setContentsMargins(16, 10, 24, 22)
        layout.addLayout(content, 1, 1)
        layout.setRowStretch(1, 1)
        footer = W.QFrame(objectName="footer")
        bottom = W.QHBoxLayout(footer)
        bottom.setContentsMargins(24, 12, 24, 12)
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.actions)
        layout.addWidget(footer, 2, 1)
        for op in OPERATIONS:
            for name in op.forms:
                self.add_form(op, getattr(window, name))
        self.buttons.button(0).setChecked(True)
        self.buttons.idClicked.connect(self.navigate)
        self.family.currentIndexChanged.connect(self.navigate)
        self.family.currentIndexChanged.connect(
            lambda board: board and window.check_nidaq_drivers()
        )
        self.navigate()
        self.body.installEventFilter(self)
        self.window.installEventFilter(self)

    def add_form(self, op, form):
        for control in [form] + form.findChildren(W.QWidget):
            control.setStyleSheet("")
            if isinstance(control, (W.QPushButton, W.QComboBox, W.QAbstractSpinBox, W.QLineEdit)):
                control.setMinimumSize(0, 0)
                control.setMaximumSize(16777215, 16777215)
        if hasattr(form, "label_warning"):
            form.yes_rt_plot_radio.setChecked(True)
            warning = form.label_warning
            warning.setText(
                "Real-time plots can affect timing. Select At the end for faster sampling."
            )
            warning.setWordWrap(True)
            warning.setMinimumSize(0, 0)
            warning.setMaximumSize(16777215, 16777215)
            warning.setStyleSheet("color:#85390F; background:#FFF2E9; padding:6px;")
        if op.key == "model":
            form.pareto_changed = self.sync
            form.system_settings_button.released.connect(self.sync)
            form.config_signal_button.released.connect(self.sync)
        device = W.QWidget()
        if not hasattr(form, "device_combo"):
            form.device_combo = form.comboBox_arduino
        form.reload_devices.setIcon(G.QIcon())
        form.reload_devices.setText("Refresh")
        form.device_combo.setAccessibleName("Device")
        form.device_combo.setPlaceholderText("Select device")
        form.device_combo.setMinimumWidth(150)
        device.setLayout(row(form.device_combo, form.reload_devices))
        device.layout().setContentsMargins(0, 0, 0, 0)
        self.devices.addWidget(device)
        if form is getattr(self.window, op.forms[0]):
            form.device_combo.currentIndexChanged.connect(self.invalidate_board)
            form.reload_devices.clicked.connect(self._reset_firmware_precheck)
        if op.key == "lqr":
            form.insert_matrices.clicked.connect(
                lambda: form.Matrices.dataEntered.connect(self.sync)
            )
        if op.key == "get":
            form.yes_radio.pressed.connect(
                lambda: setattr(self, "filter_active", form.yes_radio.isChecked())
            )
            form.yes_radio.clicked.connect(lambda: self.configure_filter(form))
        for label in form.findChildren(W.QLabel):
            if label.text().strip() == "Device:":
                label.setFixedSize(0, 0)
                label.hide()
        if hasattr(form, "yes_simulate_radio"):
            form.simulate_radio_group.buttonClicked.connect(self.sync)
        action = next(
            b
            for b in form.findChildren(W.QPushButton)
            if b.objectName().startswith("start_") or b.objectName() == "pushButton_start"
        )
        action.setText("Start acquisition" if op.key == "get" else op.title)
        self.actions.addWidget(action)
        if op.key in ("pid", "ddc"):
            signal, run = action.clicked, form.show_graph_window
        else:
            suffix = "LQR_Control" if op.key == "lqr" else action.objectName()[6:]
            signal, run = action.released, getattr(form, "start_func_" + suffix)
        signal.disconnect(run)
        signal.connect(lambda: self.execute(run))
        scroll = W.QScrollArea()
        scroll.setWidgetResizable(True)
        if op.group == "Experiments":
            scroll.setWidget(experiment(form, op.key))
            if op.key == "model":
                from .multiobjective_identification import run_workbench_static_sweep

                button = form.run_static_sweep
                button.clicked.connect(
                    lambda: self.execute(
                        lambda: run_workbench_static_sweep(form), standalone=button
                    )
                )
        else:
            scroll.setWidget(control_form(form, op.key, form is getattr(self.window, op.forms[1])))
            form.show()
        numeric_format(scroll)
        self.forms.addWidget(scroll)
        for control in [form.device_combo] + scroll.findChildren(W.QWidget):
            if isinstance(control, W.QTableWidget):
                control.itemChanged.connect(self.sync)
            elif isinstance(control, W.QComboBox):
                control.currentTextChanged.connect(self.sync)
            elif isinstance(control, W.QAbstractSpinBox):
                control.valueChanged.connect(self.sync)
            elif isinstance(control, W.QAbstractButton):
                control.toggled.connect(self.sync)
            elif isinstance(control, W.QLineEdit):
                control.textChanged.connect(self.sync)

    def execute(self, run, *, standalone=None):
        if not (self.actions if standalone is None else standalone).isEnabled():
            return
        previous = self.window.fetched_object
        arduino_acquisition = self.op.key == "get" and not self.family.currentIndex()
        if arduino_acquisition:
            self.verified_port = None
        for area in (self.rail, self.family, self.devices, self.actions, self.board_setup):
            area.setEnabled(False)
        if hasattr(self.form, "run_static_sweep"):
            self.form.run_static_sweep.setEnabled(False)
        self.status.setText("Running   /   " + self.status.text())
        # PID and step-response read isEnabled() to select parameters.
        # Block interaction without changing the state of those controls.
        page = self.forms.currentWidget()
        page.setAttribute(C.Qt.WA_TransparentForMouseEvents)
        self.window.setFocus()

        try:
            run()
        finally:
            page.setAttribute(C.Qt.WA_TransparentForMouseEvents, False)
            for area in (self.rail, self.family, self.devices, self.actions, self.board_setup):
                area.setEnabled(True)
            result = self.window.fetched_object
            if arduino_acquisition and result is not previous:
                self.verified_port = result.com_port
            self.sync()
        ni_generation = self.op.key == "send" and self.family.currentIndex() == 1
        if result is not previous and result is not None:
            heading = "Session complete"
            icon = W.QMessageBox.Information
            arduino_step = self.op.key == "step" and self.family.currentIndex() == 0
            lines = session_report(result, arduino_step=arduino_step)
            if getattr(result, "save", False) and getattr(result, "save_errors", None):
                heading, icon = "Session complete with save errors", W.QMessageBox.Warning
            if ni_generation:
                generated = len(next(iter(result.sent_data_history.values()), ()))
                error = result.ni_generation_error
                if error and not generated:
                    heading, icon = "Generation failed", W.QMessageBox.Critical
                elif error or generated != result.ni_generation_expected:
                    heading, icon = "Generation incomplete", W.QMessageBox.Warning
                lines.insert(0, f"{generated}/{result.ni_generation_expected} samples per channel")
                if result.output_source:
                    lines.append(result.output_source)
                if error:
                    lines.append(error)
            elif self.op.key == "send":
                generated = len(next(iter(result.sent_data_history.values()), ()))
                expected = result.arduino_generation_expected
                error = result.arduino_generation_error
                if result.arduino_generation_cancelled:
                    heading, icon = "Generation cancelled", W.QMessageBox.Warning
                elif not result.arduino_generation_complete or generated != expected:
                    if generated:
                        heading, icon = "Generation incomplete", W.QMessageBox.Warning
                    else:
                        heading, icon = "Generation failed", W.QMessageBox.Critical
                lines.insert(0, f"{generated}/{expected} samples per channel")
                if result.output_source:
                    lines.append(result.output_source)
                if error:
                    lines.append(error)
            if arduino_step:
                state = result.arduino_step_state
                if state == "rejected":
                    heading, icon = "Configuration rejected", W.QMessageBox.Warning
                elif state == "cancelled":
                    heading, icon = "Session cancelled", W.QMessageBox.Warning
                elif state == "incomplete":
                    heading, icon = "Session incomplete", W.QMessageBox.Warning
                elif state == "failed":
                    heading, icon = "Session failed", W.QMessageBox.Critical
                times = result.time_var.values()
                received = len(next(iter(times), ()))
                elapsed = max((channel[-1] for channel in times if channel), default=0.0)
                lines[:0] = [
                    f"{received}/{result.cycles} samples per channel",
                    f"{elapsed:.6g} s measured / {result.session_duration:g} s requested",
                ]
                if result.arduino_step_error:
                    lines.append(result.arduino_step_error)
            if self.op.key == "ddc" and self.family.currentIndex() == 1:
                state = result.get("state")
                if state == "STOPPED":
                    heading, icon = "Session cancelled", W.QMessageBox.Warning
                elif state == "FAILED":
                    heading, icon = "Session failed", W.QMessageBox.Critical
                data = result.get("data", {})
                lines.extend(
                    f"{phase} {len(data.get(key, ()))} samples"
                    for phase, key in (
                        ("Collection", "collection_time"),
                        ("Control", "control_time"),
                    )
                )
                if result.get("error"):
                    lines.append(result["error"])
            self.status.setText("   /   ".join([heading, *lines[:1]]))
            if self.notice is None:
                self.notice = W.QMessageBox(icon, heading, "", parent=self.window)
                self.notice.setWindowModality(C.Qt.NonModal)
            self.notice.setIcon(icon)
            self.notice.setWindowTitle(heading)
            self.notice.setText("\n".join([heading, *lines]))
            self.notice.show()

        if result is not previous and self.op.key == "lqr":
            from .presentation import feedback_mode

            self.status.setText("LQR   /   " + feedback_mode(result))

    def configure_filter(self, form):
        dialog = form.filterWindow
        dialog.hide()
        dialog.enable_preview(form.Ts_in.value())
        dialog.setWindowModality(C.Qt.ApplicationModal)
        dialog.installEventFilter(self)
        dialog.dataEntered.connect(lambda _: dialog.setProperty("accepted", True))
        dialog.dataEntered.connect(self.sync)
        dialog.show()

    def eventFilter(self, obj, event):
        if obj is self.window and event.type() == C.QEvent.Close:
            if not self.family.isEnabled():
                event.ignore()
                return True
            self._precheck_timer.stop()
            if self._firmware_worker is not None:
                self._close_after_precheck = True
                self._firmware_worker.requestInterruption()
                event.ignore()
                return True
            for name in ("benchmarking", "firmware_upload"):
                tool = getattr(self.window, name, None)
                if tool is not None and tool.isVisible() and not tool.close():
                    event.ignore()
                    tool.raise_()
                    return True
        if event.type() == C.QEvent.Resize and obj is self.body:
            compact = obj.width() < 1150 or obj.height() < 650
            self.session.setHidden(compact)
            self.summary.setHidden(compact)
            # The hardware button leaves the hidden panel for the header, keeping its state.
            if compact != (self.header.indexOf(self.board_setup) >= 0):
                if compact:
                    self.header.insertWidget(
                        self.header.indexOf(self.help_button), self.board_setup
                    )
                else:
                    self.session_layout.addWidget(self.board_setup)
            rail_size = self.rail.widget().minimumSizeHint()
            width = rail_size.width() + 2 * self.rail.frameWidth()
            if rail_size.height() > obj.height():
                width += self.rail.verticalScrollBar().sizeHint().width()
            self.rail.setFixedWidth(width)
        if event.type() == C.QEvent.Close and obj is getattr(self.form, "filterWindow", None):
            if not obj.property("accepted") and not self.filter_active:
                off = self.form.no_radio if hasattr(self.form, "no_radio") else self.form.No_radio
                off.setChecked(True)
            self.sync()
        return super().eventFilter(obj, event)

    def reopen(self, name):
        tool = getattr(self.window, name, None)
        if tool is not None and tool.isVisible():
            tool.raise_()
            tool.activateWindow()
            return True
        return False

    def benchmark(self):
        if self._firmware_worker is not None and not self.family.currentIndex():
            return
        if self.reopen("benchmarking"):
            return
        (self.window.open_benchmarking_arduino, self.window.open_benchmarking_nidaq)[
            self.family.currentIndex()
        ]()

    def help(self):
        board = ("arduino", "nidaq")[self.family.currentIndex()]
        webbrowser.open(f"https://pydaq.org/{GUIDES[self.op.key]}_{board}/")

    def setup(self):
        if self._firmware_worker is not None and not self.family.currentIndex():
            return
        if not self.family.currentIndex() and self.reopen("firmware_upload"):
            return
        (self.window.open_firmware_upload_arduino, self.window.open_nidaq_drivers_website)[
            self.family.currentIndex()
        ]()

    def bind_firmware(self, editor):
        editor.setWindowModality(C.Qt.ApplicationModal)
        if self.family.currentIndex():
            return
        port = self.form.device_combo.currentData()
        editor.select_port(port)
        if not port or editor.device_combo.currentData() != port:
            self._firmware_checks.pop(port, None)
            self.invalidate_board()
        elif self._port_verified(port):
            editor._phase("Firmware verified for this port. Use Check firmware to verify again.")
        editor.target_invalidated.connect(self._reset_firmware_precheck)
        editor.firmware_checked.connect(self.firmware_checked)

    def enable_firmware_precheck(self):
        self._precheck_enabled = True
        self.sync()

    def _precheck_port(self):
        simulation = getattr(self.form, "yes_simulate_radio", None)
        if (
            not self._precheck_enabled
            or not self.window.isVisible()
            or not self.family.isEnabled()
            or self.family.currentIndex()
            or self._firmware_worker is not None
            or (simulation is not None and simulation.isChecked())
        ):
            return None
        for name in ("firmware_upload", "benchmarking"):
            tool = getattr(self.window, name, None)
            if tool is not None and tool.isVisible():
                return None
        port = self.form.device_combo.currentData()
        return (
            port
            if port and port != self.verified_port and port not in self._firmware_checks
            else None
        )

    def _start_firmware_precheck(self):
        from .firmware_arduino_widget import FirmwareCheckWorker

        port = self._precheck_port()
        if port:
            self._firmware_worker = worker = FirmwareCheckWorker(port, identity_only=True)
            self._discard_firmware_result = False
            worker.setParent(self)
            worker.finished.connect(self._firmware_precheck_finished)
            worker.start()
            self.sync()

    def _firmware_precheck_finished(self):
        worker, self._firmware_worker = self._firmware_worker, None
        if not self._discard_firmware_result and not self._close_after_precheck:
            self._firmware_checks[worker.port] = worker.ready
            if worker.ready and getattr(worker, "board", None):
                self._port_boards[worker.port] = worker.board
        worker.deleteLater()
        if self._close_after_precheck:
            self._close_after_precheck = False
            self.window.close()
        else:
            self.sync()

    def _reset_firmware_precheck(self):
        from ..utils.arduino_blocks import clear_board_cache

        clear_board_cache()
        self._firmware_checks.clear()
        self._port_boards.clear()
        self._applied_arduino_board = object()
        if self._firmware_worker is not None:
            self._discard_firmware_result = True
            self._firmware_worker.requestInterruption()
        self.invalidate_board()

    def _detected_arduino_board(self, port):
        if not port:
            return None
        if port in self._port_boards:
            return self._port_boards[port]
        from ..utils.arduino_boards import usb_model
        from .gui_helpers import list_serial_ports

        device = next((p for p in list_serial_ports() if p.device == port), None)
        return usb_model(device) if device is not None else None

    def _sync_arduino_pins(self):
        from .gui_helpers import apply_arduino_board_pins

        combo = self.form.device_combo if not self.family.currentIndex() else self._arduino_combo
        board = self._detected_arduino_board(combo.currentData())
        if board == self._applied_arduino_board:
            return
        self._applied_arduino_board = board
        for op in OPERATIONS:
            apply_arduino_board_pins(getattr(self.window, op.forms[0]), board)

    def invalidate_board(self):
        self.verified_port = None
        self.sync()

    def firmware_checked(self, port, ready):
        combo = self.form.device_combo
        if ready and not combo.currentData():
            self.form.reload_devices.click()
            combo.setCurrentIndex(combo.findData(port))
        self.verified_port = port if ready and combo.currentData() == port else None
        if self._precheck_enabled:
            self._firmware_checks[port] = ready
        self.sync()

    def _port_verified(self, port):
        return port and (port == self.verified_port or self._firmware_checks.get(port, False))

    def update_board_action(self, simulation):
        self.board_setup.setHidden(simulation)
        if self.family.currentIndex():
            text, background = "NI-DAQmx drivers ↗", "#234969"
            hint = "Open the NI-DAQmx driver download page"
        else:
            port = self.form.device_combo.currentData()
            ready = self._port_verified(port)
            checking = self._firmware_worker is not None and self._firmware_worker.port == port
            state = (
                "Checking firmware…"
                if checking
                else "Verified"
                if ready
                else "Check firmware"
                if port
                else "No port"
            )
            text = f"Hardware Setup   ·   {state}"
            background = "#116448" if ready else "#864309"
            hint = "Check or upload Arduino firmware. Verified refers to the last successful check."
        if self.family.isEnabled():
            self.board_setup.setEnabled(
                bool(self.family.currentIndex()) or self._firmware_worker is None
            )
        if text != self.board_setup.text():
            self.board_setup.setText(text)
            self.board_setup.setToolTip(hint)
            self.board_setup.setStyleSheet(
                f"QPushButton {{ background: {background}; color: white; border: 2px solid {background}; }}"
                "QPushButton:hover, QPushButton:focus { border-color: #102338; }"
                "QPushButton:pressed { background: #102338; border-color: #102338; padding-top: 2px; padding-left: 2px; }"
                "QPushButton:disabled { background: #465C70; border-color: #465C70; }"
            )

    def navigate(self):
        board = self.family.currentIndex()
        index = self.buttons.checkedId()
        self.op = OPERATIONS[index]
        self.form = getattr(self.window, self.op.forms[board])
        if not board and self.form.device_combo is not self._arduino_combo:
            port = self._arduino_combo.currentData()
            self._arduino_combo = combo = self.form.device_combo
            # Follow the session port even if the forms enumerated USB devices in different orders.
            with C.QSignalBlocker(combo):
                if port and combo.findData(port) < 0:
                    self.form.update_com_ports()
                combo.setCurrentIndex(combo.findData(port) if port else -1)
        self.heading.setText(self.op.title)
        for stack in (self.forms, self.devices, self.actions):
            stack.setCurrentIndex(index * 2 + board)
        self.sync()

    def sync(self):
        f = self.form
        for label in f.findChildren(W.QLabel):
            if label.text() == "Device:":
                label.hide()
        simulation = hasattr(f, "yes_simulate_radio") and f.yes_simulate_radio.isChecked()
        self.devices.setHidden(simulation)
        if not self.family.currentIndex():
            self._sync_arduino_pins()
        self.update_board_action(simulation)
        if self.op.group == "Control":
            mode = "simulation" if simulation else "hardware"
            verb = "Open" if self.op.key == "ddc" else "Start"
            self.actions.currentWidget().setText(f"{verb} {mode}")
        device = "Simulation" if simulation else f.device_combo.currentText()
        channels = {}
        for key, name in (("inputs", "ai_channel_combo"), ("outputs", "ao_channel_combo")):
            combo = getattr(f, name, None)
            if hasattr(f, "channel_combo") and key in self.op.requires:
                combo = f.channel_combo
            if combo is not None:
                channels[key] = combo.currentText()
        error = (
            ""
            if simulation
            else self.op.blocked(channels)
            if device
            else "Select a device or refresh the list."
        )
        if not error and not self.family.currentIndex():
            if len(channels.get("inputs", "").split(",")) > 6:
                error = "Arduino reads at most 6 analog inputs at once."
            elif self.op.key != "step" and len(channels.get("outputs", "").split(",")) > 12:
                error = "Arduino drives at most 12 outputs at once."
        if device and not simulation and hasattr(f, "channel_actions") and not f.channel_actions:
            error = f"No physical {self.op.requires[0]} available. Check the device or refresh the list."
            channels.clear()
        if self.op.key == "ddc":
            f.ddc_issue.hide()
            groups = f.ddc_coefficient_groups if simulation else f.ddc_coefficient_groups[:3]
            for toggle, table, read in groups:
                try:
                    read()
                except ValueError as exc:
                    error = f"Check the coefficient table. {exc}"
                    f.ddc_review_target = toggle, table
                    f.ddc_issue.setText(
                        f'Check coefficients in <a href="coefficients">{escape(toggle.text())}</a>.'
                    )
                    f.ddc_issue.show()
                    break
        if self.op.key == "lqr" and f.A is None:
            error = "Define the system and LQR matrices."
        elif self.op.key == "lqr" and not simulation and not error:
            n, m = np.shape(f.A)[0], np.shape(f.B)[1]
            if (len(f.get_selected_ai()), len(f.get_selected_ao())) != (n, m):
                error = (
                    f"The LQR matrices have {n} states and {m} inputs: select {n} analog "
                    f"input{'s' if n > 1 else ''} and {m} output{'s' if m > 1 else ''}."
                )
        if self.op.key == "step":
            source_kind = (
                f.signal_source_combo.currentData() if hasattr(f, "signal_source_combo") else "step"
            )
            is_step = source_kind == "step"
            is_file = source_kind == "file"
            is_arduino_step = not hasattr(f, "step_range_min_in")
            if hasattr(f, "step_time_label"):
                f.step_time_label.setVisible(is_step)
                f.step_on_s_in.setVisible(is_step)
                f.pid_label.setVisible(is_step)
                f.yes_pid_radio.setVisible(is_step)
                f.no_pid_radio.setVisible(is_step)
                f.PID_comboBox.setVisible(is_step)
                f.step_preview_label.setVisible(is_step)
                f.open_loop_preview.setVisible(not is_step)
                f.sesh_dur_in.setEnabled(not is_file)
            if hasattr(f, "stimulus_file_edit"):
                f.stimulus_file_edit.setVisible(is_file)
                f.stimulus_file_browse.setVisible(is_file)
                f.signal_summary_label.setVisible(not is_step and not is_file)
                f.signal_config_button.setVisible(not is_step and not is_file)
            if is_arduino_step and getattr(f, "_last_open_loop_pwm", None) != (not is_step):
                from .gui_helpers import apply_arduino_board_pins

                f._last_open_loop_pwm = not is_step
                apply_arduino_board_pins(f, self._applied_arduino_board)
            if is_step:
                if not error:
                    if f.step_on_s_in.value() >= f.sesh_dur_in.value():
                        error = "Step time must be shorter than the session duration."
                    elif (
                        hasattr(f, "step_range_min_in")
                        and f.step_range_min_in.value() == f.step_range_max_in.value()
                    ):
                        error = "Initial and final voltages are equal, so there is no step."
            else:
                if is_file:
                    stim_sig, stim_problem = read_signal_file(f.stimulus_file_edit.text())
                    stim_label = "Stimulus file"
                    if stim_sig is not None:
                        if stim_sig.ndim == 2 and stim_sig.shape[1] == 1:
                            stim_sig = stim_sig.ravel()
                        if stim_sig.ndim != 1 or stim_sig.size < 2:
                            stim_problem = "Stimulus file must contain a single-column waveform with at least 2 samples."
                        elif is_arduino_step and (stim_sig.min() < 0.0 or stim_sig.max() > 5.0):
                            stim_problem = (
                                f"Signal values from {stim_sig.min():.3g} to {stim_sig.max():.3g} V "
                                "are outside the Arduino 0–5 V range."
                            )
                        elif not is_arduino_step:
                            low_v, high_v = sorted(
                                (f.step_range_min_in.value(), f.step_range_max_in.value())
                            )
                            if stim_sig.min() < low_v or stim_sig.max() > high_v:
                                stim_problem = (
                                    f"Signal values from {stim_sig.min():.3g} to {stim_sig.max():.3g} V "
                                    "are outside the output range."
                                )
                else:
                    from .signal_generation_sources import (
                        SIGNAL_SOURCE_LABELS,
                        generate_source_waveform,
                    )

                    stim_label = SIGNAL_SOURCE_LABELS.get(source_kind, "Stimulus")
                    if is_arduino_step:
                        bounds = (0.0, 5.0)
                    else:
                        low_v, high_v = sorted(
                            (f.step_range_min_in.value(), f.step_range_max_in.value())
                        )
                        bounds = (low_v, high_v) if low_v < high_v else (0.0, 5.0)
                    try:
                        stim_sig, stim_summary = generate_source_waveform(
                            source_kind,
                            f.Ts_in.value(),
                            f.sesh_dur_in.value(),
                            bounds,
                            params=f.signal_source_settings.get(source_kind),
                            arduino=is_arduino_step,
                        )
                        stim_problem = None
                        f.signal_summary_label.setText(stim_summary)
                    except ValueError as exc:
                        stim_sig, stim_problem = None, str(exc)
                        f.signal_summary_label.setText(stim_problem)
                update_signal_preview(
                    f.open_loop_preview,
                    stim_sig,
                    stim_problem,
                    digital=is_arduino_step,
                    source_label=stim_label,
                )
                error = error or stim_problem or ""
        signal = None
        if self.op.key == "send":
            is_arduino_send = not hasattr(f, "out_range_min_in")
            source_kind = (
                f.signal_source_combo.currentData() if hasattr(f, "signal_source_combo") else "file"
            )
            is_file = source_kind == "file"
            if hasattr(f, "signal_duration_in"):
                f.signal_duration_in.setVisible(not is_file)
                f.signal_duration_label.setVisible(not is_file)
                f.signal_summary_label.setVisible(not is_file)
                f.signal_config_button.setVisible(not is_file)
                f.path_line_edit.setVisible(is_file)
                f.path_folder_browse.setVisible(is_file)
                f.signal_section_label.setText("Signal file" if is_file else "Signal parameters")
            if is_file:
                signal, problem = read_signal_file(f.path_line_edit.text())
                source_label = "Signal file"
            else:
                from .signal_generation_sources import (
                    SIGNAL_SOURCE_LABELS,
                    generate_source_waveform,
                )

                source_label = SIGNAL_SOURCE_LABELS.get(source_kind, "Signal")
                bounds = (
                    (0.0, 5.0)
                    if is_arduino_send
                    else (f.out_range_min_in.value(), f.out_range_max_in.value())
                )
                try:
                    signal, summary = generate_source_waveform(
                        source_kind,
                        f.Ts_in.value(),
                        f.signal_duration_in.value(),
                        bounds,
                        params=f.signal_source_settings.get(source_kind),
                        arduino=is_arduino_send,
                    )
                    problem = None
                    f.signal_summary_label.setText(summary)
                except ValueError as exc:
                    signal, problem = None, str(exc)
                    f.signal_summary_label.setText(problem)
            update_signal_preview(
                f.signal_preview,
                signal,
                problem,
                digital=is_arduino_send,
                source_label=source_label,
            )
            if signal is not None:
                columns = signal.shape[1] if signal.ndim == 2 else 1
                outputs = len(f.get_selected_channels())
                if columns > 1 and outputs and columns != outputs:
                    problem = f"The signal file has {columns} columns but {outputs} output " + (
                        "channel is selected." if outputs == 1 else "channels are selected."
                    )
                elif not is_arduino_send and (
                    signal.min() < f.out_range_min_in.value()
                    or signal.max() > f.out_range_max_in.value()
                ):
                    problem = (
                        f"Signal values from {signal.min():.3g} to {signal.max():.3g} V are outside "
                        "the output range."
                    )
                elif is_arduino_send and (signal.min() < 0.0 or signal.max() > 5.0):
                    problem = (
                        f"Signal values from {signal.min():.3g} to {signal.max():.3g} V are outside "
                        "the Arduino 0–5 V range."
                    )
            error = error or problem or ""
        if (
            not error
            and hasattr(f, "yes_save_radio")
            and f.yes_save_radio.isChecked()
            and not f.path_line_edit.text().strip()
        ):
            error = "Select a save folder or turn off saving."
        period = getattr(f, "Ts_in", None) or getattr(f, "doubleSpinBox_period", None)
        if period and period.value() <= 0:
            error = "Sample period must be greater than 0 s."
        if self.op.key == "model":
            setup = f.pareto_setup
            show_sweep = bool(f.multiobjective.isChecked() and setup and setup.sweep)
            f.run_static_sweep.setVisible(show_sweep)
            if not error:
                f.run_static_sweep.setEnabled(
                    bool(
                        self.family.isEnabled()
                        and show_sweep
                        and (self.family.currentIndex() or self._firmware_worker is None)
                    )
                )
                error = identification_split_problem(f)
            else:
                f.run_static_sweep.setEnabled(False)
        if not error and hasattr(f, "adc_profile"):
            from pydaq.utils.arduino_blocks import adc_scan_floor

            profile = f.adc_profile.currentData()
            inputs = len(channels["inputs"].split(","))
            minimum = adc_scan_floor(profile, inputs)
            if round(period.value() * 1e6) < minimum:
                error = f"Choose at least {minimum} µs for the {profile} profile."
        if not self.family.isEnabled():
            return
        if (
            not error
            and not simulation
            and not self.family.currentIndex()
            and self._firmware_worker is not None
        ):
            error = "Checking Arduino firmware…"
        self.actions.setEnabled(not error)
        self.status.setText(error or f"{self.family.currentText()}   /   {device}")
        lines = []
        if not device:
            lines.append("Reconnect the device and select Refresh.")
            lines.append("Check the cable, port and device driver.")
            if self.op.group == "Control":
                lines.append("Simulation is available without a board.")
        if simulation:
            lines.append("Hardware inactive")
            if self.op.key != "ddc" and not error and hasattr(f, "lineEdit_numerator"):
                lines.extend(
                    [
                        "Numerator   " + f.lineEdit_numerator.text(),
                        "Denominator   " + f.lineEdit_denominator.text(),
                    ]
                )
        if self.op.key == "pid":
            lines.append("Controller   " + f.comboBox_type.currentText())
            terms = [f"{f.doubleSpinBox_kp.value():g}"]
            if f.doubleSpinBox_ki.isEnabled():
                terms.append(f"{f.doubleSpinBox_ki.value():g}/s")
            if f.doubleSpinBox_kd.isEnabled():
                terms.append(f"{f.doubleSpinBox_kd.value():g} s")
            lines.append("C(s)   " + " + ".join(terms))
            unit = (
                f.lineEdit_unit.text()
                if f.comboBox_setpoint.currentIndex() == 2
                else f.comboBox_setpoint.currentText()
            )
            lines.append(f"Setpoint   {f.doubleSpinBox_setpoint.value():g} {unit}")
        elif self.op.key == "lqr":
            if simulation and hasattr(f, "Arduino_PWM_radio"):
                mode = "PWM (0–5 V)" if f.Arduino_PWM_radio.isChecked() else "Free output"
                lines.append("Output   " + mode)
            lines.append(
                "Matrices required   Not configured" if f.A is None else f"States   {f.n_states}"
            )
            lines.append("Reference   " + ("On" if f.yes_reference_radio.isChecked() else "Off"))
        elif self.op.key == "ddc":
            f.ddc_plant_model.setText(
                ddc_transfer("G(z)", f.lineEdit_numerator, f.lineEdit_denominator)
            )
            reference = ddc_transfer("M(z)", f.lineEdit_num_M, f.lineEdit_den_M)
            basis_count = f.plainTextEdit_beta.rows_spin.value()
            f.ddc_design_model.setText(
                f"{reference} &nbsp;·&nbsp; β basis functions: {basis_count}"
                f" &nbsp;·&nbsp; Instrument length: {f.spinBox_l.value()}"
            )
            lines.append(
                f"Setpoint   {f.doubleSpinBox_setpoint.value():g} · {f.comboBox_setpoint.currentText()}"
            )
            lines.append(reference_model_check(f.lineEdit_num_M, f.lineEdit_den_M))
            paths = {key: getattr(f, f"lineEdit_{key}_data_path").text().strip() for key in "uyrt"}
            paths = {key: path for key, path in paths.items() if path}
            f.ddc_files_model.setText(
                "Open loop uses u and y. Closed loop adds r. A combined recording can supply u, y and t."
            )
            if paths:
                selected = ", ".join(paths)
                f.ddc_files_model.setText(f"Files selected: {selected}")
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
                    lines.extend(
                        f"Missing {key} for paired data" for key in "uy" if key not in paths
                    )
        elif self.op.key == "step":
            lines.append(f"Step time   {f.step_on_s_in.value():g} s")
            if hasattr(f, "step_range_min_in"):
                lines.append(
                    f"Step   {f.step_range_min_in.value():g} → {f.step_range_max_in.value():g} V"
                )
            else:
                lines.append("Step   0 → 5 V")
        elif self.op.key == "model":
            from ..utils.identification import (
                BASES,
                INFORMATION_CRITERIA,
                ORDER_SELECTION_METHODS,
                SELECTION_METHODS,
            )

            lines.append("Excitation   " + f.inp_signal_combo.currentText())
            auto_prbs = f.excitation_combo.currentData() == "prbs" and getattr(
                f, "automatic_prbs", False
            )
            if f.excitation_combo.currentData() == "prbs" and not auto_prbs:
                lines.append(f"Bits   {f.signal_bits}   /   Seed   {f.signal_seed}")
            if hasattr(f, "prbs_low"):
                label = "Levels" if f.excitation_combo.currentData() == "prbs" else "Output range"
                low, high = f.prbs_low, f.prbs_high
                if auto_prbs and not hasattr(f, "terminal_config_combo"):
                    low, high = (int(level / 5 * 255) * 5 / 255 for level in (low, high))
                lines.append(f"{label}   {low:g} → {high:g} V")
            from .gui_helpers import identification_model_arguments

            options = identification_model_arguments(f)
            lines.append("Estimator   " + options["estimator"])
            method = options.get("selection_method", "frols")
            criterion = INFORMATION_CRITERIA[options.get("information_criterion", "aic")]
            basis = BASES[options.get("basis", "polynomial")]
            description = SELECTION_METHODS[method]
            if method in ORDER_SELECTION_METHODS:
                description += f" · {criterion}"
            if f.multiobjective.isChecked() and f.pareto_setup and f.pareto_setup.method == "ails":
                description = "AILS · " + description
            lines.append(f"Model   {description} · {basis}")
            counts, _, notice = _identification_samples(f)
            if notice:
                lines.append(notice)
            if f.identification_mode.currentData() == "live":
                lines.append(f"Live window   {f.perc_value:g}% validation target")
            elif counts is not None:
                train, valid = counts[:2]
                text = f"Planned samples   {max(0, train)} training / {valid} validation"
                if len(counts) == 3:
                    text += f" / {counts[2]} test"
                lines.append(text)
                if f.offline_selection.isChecked():
                    lines.append("Scoring   After search lag selection")
                else:
                    lag = max(f.inp_lag, f.out_lag)
                    lines.append(
                        f"Validation   {max(0, valid - lag)} forecasts after {lag} initial samples"
                    )
            elif auto_prbs:
                if f.offline_selection.isChecked() or f.multiobjective.isChecked():
                    lines.append("Split   60% train / 20% valid / 20% test (1 PRBS period)")
                else:
                    lines.append(
                        f"Validation   {f.perc_value:g}% chronological split (1 PRBS period)"
                    )
            lines.append(f"Start identification at   {f.save_time_in.value():g} s")
        if not simulation:
            lines.extend(f"{key.title()}   {value}" for key, value in channels.items())
        if period and period.value():
            lines += [
                f"Requested rate   {1 / period.value():g} Hz",
                f"Sample spacing   {period.value() * 1000:g} ms",
            ]
        if hasattr(f, "sesh_dur_in"):
            lines.append(f"Duration   {f.sesh_dur_in.value():g} s")
        if hasattr(f, "adc_profile") and f.adc_profile.currentData() == "performance":
            lines.append("Faster ADC clock may reduce effective resolution.")
        if self.op.key == "get":
            lines.append(
                "Filter   "
                + (
                    filter_description(getattr(f, "filter_settings", None))
                    if f.yes_radio.isChecked()
                    else "Off"
                )
            )
        if self.op.key == "send":
            if hasattr(f, "out_range_min_in"):
                lines.append(
                    f"Output range   {f.out_range_min_in.value():g} to {f.out_range_max_in.value():g} V"
                )
                lines.append("Timing   Hardware-timed AO (software fallback if unsupported)")
            else:
                lines.append("Clock   Firmware G2 or S1 if supported, otherwise host")
                lines.append("Digital output   5 V above 2.5 V, otherwise 0 V")
            lines.append("Signal file   " + f.path_line_edit.text())
            if signal is not None:
                if f.save_timestamps.isChecked():
                    src = Path(
                        f.path_line_edit.text().strip() or get_default_desktop_path()
                    ).expanduser()
                    base_dir = src if src.is_dir() else src.parent
                    lines.append(f"Save to   {base_dir / 'signal_generation_...'}")
                samples, columns = signal.shape[0], (signal.shape[1] if signal.ndim == 2 else 1)
                lines.append(
                    f"Signal   {samples} samples × {columns} column" + ("s" if columns > 1 else "")
                )
                if period and period.value() > 0:
                    lines.append(f"Duration   {samples * period.value():g} s")
                lines.append(f"Range   {signal.min():.3g} to {signal.max():.3g} V")
        if hasattr(f, "yes_save_radio"):
            lines.append(
                "Save to   " + f.path_line_edit.text()
                if f.yes_save_radio.isChecked()
                else "Save data   Off"
            )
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
        if self.op.key == "get" and period.value() > 0:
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
        self.summary.setText("".join(summary))
        if self._precheck_port():
            self._precheck_timer.start(0)
