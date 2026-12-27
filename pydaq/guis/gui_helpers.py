import os

import numpy as np
import serial.tools.list_ports
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QLineEdit,
    QMenu,
    QScrollArea,
    QToolBar,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)
from scipy import signal

from .error_window_gui import Error_window
from .realtime_plot import RealtimePlotWindow, show_pid_equation_label

# Arduino Uno pins with hardware PWM, the only ones that give a continuous control effort.
# Pins of every supported board (Uno, Nano, Mega and Leonardo). The user picks the ones of their board.
ARDUINO_ANALOG_INPUTS = [f"A{i}" for i in range(16)]
ARDUINO_DIGITAL_PINS = [f"D{i}" for i in range(2, 54)]
ARDUINO_PWM_PINS = [f"D{i}" for i in (*range(2, 14), 44, 45, 46)]
ARDUINO_DEFAULT_PWM_PIN = "D3"  # PWM on every supported board


class GuiSignals(QObject):
    returned = Signal(object)


class ClickableLineEdit(QLineEdit):
    """
    Custom QLineEdit that emits a signal when clicked,
    used to trigger ComboBox menus in PYDAQ.
    """

    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


def show_error(message):
    """Display an error dialog with the given message."""
    error_w = Error_window()
    error_w.ui.confirm.setText(message)
    error_w.exec()


def locate_directory(parent, line_edit, caption="Choose a folder to save the data file"):
    """Open a folder browser and populate line_edit with the chosen path."""
    output_folder_path = QFileDialog.getExistingDirectory(parent, caption=caption)
    if output_folder_path:
        line_edit.setText(os.path.normpath(output_folder_path))


def locate_dat_file(parent, line_edit, caption="Search for the data file"):
    """Open a .dat file browser and populate line_edit with the chosen path."""
    data_path = QFileDialog.getOpenFileName(
        parent,
        caption=caption,
        filter="DAT Files (*.dat);;All Files (*)",
    )[0]
    if data_path:
        line_edit.setText(os.path.normpath(data_path))


def list_serial_ports():
    """Return available serial ports, filtering out Linux phantom ttyS* ('n/a') entries."""
    ports = []
    for port in serial.tools.list_ports.comports():
        desc = (getattr(port, "description", "") or "").strip().lower()
        hwid = (getattr(port, "hwid", "") or "").strip().lower()
        if desc == "n/a" and hwid in ("", "n/a"):
            continue
        ports.append(port)
    return ports


def port_label(port):
    """Name a serial port by its description, adding the device path when it is missing."""
    desc = port.description or port.device
    return desc if port.device in desc else f"{desc} ({port.device})"


def update_com_ports_combo(combo):
    """Refresh a combo box with the available serial ports, preserving selection.

    The port device is stored as item data, since boards may share the same description.
    """
    selected = combo.currentData()

    combo.clear()
    ports = list_serial_ports()
    for port in ports:
        combo.addItem(port_label(port), port.device)
    restore_device(combo, selected)
    return ports


def restore_device(combo, selected):
    """Keep a hardware selection by ID, including across repeated refreshes."""
    index_current = combo.findData(selected)
    if index_current != -1 or (selected is not None or combo.property("selectionLost")):
        combo.setProperty("selectionLost", index_current == -1)
        combo.setCurrentIndex(index_current)


def populate_nidaq_info(widget, nidaq_available, nidaqmx_module):
    """Populate NI-DAQ device metadata attributes on a widget."""
    widget.device_names = []
    widget.device_categories = []
    widget.device_type = []

    if not nidaq_available or nidaqmx_module is None:
        return

    try:
        widget.local_system = nidaqmx_module.system.System.local()
        for device in widget.local_system.devices:
            widget.device_names.append(device.name)
            widget.device_categories.append(device.product_category)
            label = f"{device.product_type} ({device.name})"
            widget.device_type.append(label)
    except (OSError, Exception):
        widget.device_names = []
        widget.device_categories = []
        widget.device_type = []


def ni_inputs_accepting(device, terminal):
    """Analog inputs of an NI-DAQ device that accept a terminal configuration ("Diff", "RSE" or "NRSE")."""
    import nidaqmx
    from nidaqmx.constants import TerminalConfiguration

    wanted = TerminalConfiguration[{"Diff": "DIFF"}.get(terminal, terminal)]
    return [
        c.name
        for c in nidaqmx.system.device.Device(device).ai_physical_chans
        if wanted in c.ai_term_cfgs
    ]


def check_ni_inputs(channels, terminal):
    """Raise before any task is created when a selected input does not accept the terminal configuration."""
    refused = []
    for device in dict.fromkeys(c.split("/")[0] for c in channels):
        accepted = ni_inputs_accepting(device, terminal)
        refused += [c for c in channels if c.startswith(device + "/") and c not in accepted]
    if refused:
        raise ValueError(
            f"{', '.join(refused)} do not accept the {terminal} terminal configuration. "
            "Select other analog inputs or another terminal configuration."
        )


def _ni_device_name(widget):
    combo = widget.device_combo
    if combo.currentData():
        return combo.currentData()
    try:
        return widget.device_names[widget.device_type.index(combo.currentText())]
    except (AttributeError, ValueError):
        return None


def selected_ni_inputs(widget):
    """Inputs selected on an NI-DAQ form, whether it picks one input or several."""
    actions = getattr(widget, "channel_actions", getattr(widget, "ai_actions", None))
    if actions is not None:
        return [a.text() for a in actions if a.isChecked()]
    text = widget.ai_channel_combo.currentText()
    return [text] if text else []


def _ni_inputs_or_none(device, terminal):
    if not device:
        return []
    try:
        return ni_inputs_accepting(device, terminal)
    except Exception:  # no driver or no device
        return []


def _report_refused(combo, inputs, selected, terminal):
    refused = [c for c in selected or () if c not in inputs]
    combo.setToolTip(f"Removed: {', '.join(refused)} do not accept {terminal}." if refused else "")


def fill_ni_input_combo(combo, device, terminal, selected=None):
    """Offer in a single-input combo only the inputs that accept the terminal configuration.

    The input in `selected` stays selected if it is still offered. Otherwise it is named in the tooltip and
    nothing is selected. Without `selected` (a new device) the first input is selected.
    """
    inputs = _ni_inputs_or_none(device, terminal)
    kept = inputs[:1] if selected is None else [c for c in selected if c in inputs]
    combo.clear()
    combo.addItems(inputs)
    combo.setCurrentIndex(combo.findText(kept[0]) if kept else -1)
    _report_refused(combo, inputs, selected, terminal)


def offer_ni_inputs(widget, selected=None):
    """Offer on an NI-DAQ form only the analog inputs that accept its terminal configuration.

    Same rules as fill_ni_input_combo, for forms that pick one input or several.
    """
    terminal = widget.terminal_config_combo.currentText()
    if hasattr(widget, "channel_actions"):
        names = (
            "channel_combo",
            "channel_menu",
            "channel_actions",
            "available_channels",
            "_update_channel_text",
        )
    elif hasattr(widget, "ai_actions"):
        names = (
            "ai_channel_combo",
            "ai_menu",
            "ai_actions",
            "available_ai_channels",
            "_update_ai_text",
        )
    else:
        fill_ni_input_combo(widget.ai_channel_combo, _ni_device_name(widget), terminal, selected)
        return
    inputs = _ni_inputs_or_none(_ni_device_name(widget), terminal)
    kept = inputs[:1] if selected is None else [c for c in selected if c in inputs]
    combo_name, menu, actions, available, update = names
    combo = getattr(widget, combo_name)
    setattr(widget, available, inputs)
    _repopulate_channel_menu(
        widget, getattr(widget, menu), combo, inputs, getattr(widget, update), actions
    )
    for action in getattr(widget, actions):
        action.blockSignals(True)  # the selector would check the first input again
        action.setChecked(action.text() in kept)
        action.blockSignals(False)
    combo.lineEdit().setText(", ".join(kept))
    _report_refused(combo, inputs, selected, terminal)


def reload_nidaq_devices(widget):
    """Refresh a widget's NI-DAQ device combo box without triggering spurious channel updates."""
    combo = widget.device_combo
    index = combo.currentIndex()
    selected = widget.device_names[index] if index >= 0 else None
    checked = {}
    has_inputs = hasattr(widget, "terminal_config_combo")
    if selected:
        for attr in ("channel_actions", "ai_actions", "ao_actions"):
            checked[attr] = {a.text() for a in getattr(widget, attr, ()) if a.isChecked()}
        if has_inputs:
            checked.pop(
                "channel_actions" if hasattr(widget, "channel_actions") else "ai_actions", None
            )
            previous_inputs = selected_ni_inputs(widget)
        output = (
            widget.ao_channel_combo.currentText() if hasattr(widget, "ao_channel_combo") else ""
        )
    widget._nidaq_info()
    widget.device_combo.currentIndexChanged.disconnect(widget.update_channels)
    widget.device_combo.clear()
    combo.addItems(widget.device_type)
    if selected is not None or combo.property("selectionLost"):
        found = selected in widget.device_names
        combo.setProperty("selectionLost", not found)
        combo.setCurrentIndex(widget.device_names.index(selected) if found else -1)
    widget.device_combo.currentIndexChanged.connect(widget.update_channels)
    widget.update_channels()
    if selected and selected == _ni_device_name(widget):
        if has_inputs:
            offer_ni_inputs(widget, previous_inputs)
        if (
            output
            and not hasattr(widget, "ao_actions")
            and widget.ao_channel_combo.findText(output) >= 0
        ):
            widget.ao_channel_combo.setCurrentText(output)
    for attr, names in checked.items():
        actions = getattr(widget, attr, ())
        if names and names.issubset(a.text() for a in actions):
            # Check retained channels before unchecking the default selection.
            for action in actions:
                if action.text() in names:
                    action.setChecked(True)
            for action in actions:
                if action.text() not in names:
                    action.setChecked(False)


def setup_channel_selector(
    parent,
    combo,
    channels,
    show_menu_cb,
    update_text_cb,
    menu_attr,
    actions_attr,
    default=None,
    *,
    scrollable=False,
):
    """Configure a combo box with a checkable multi-channel dropdown menu."""
    combo.setEditable(True)

    clickable_line = ClickableLineEdit()
    clickable_line.setReadOnly(True)
    clickable_line.setPlaceholderText("No channels available")
    clickable_line.clicked.connect(show_menu_cb)
    combo.setLineEdit(clickable_line)

    # The workbench reparents the selector when it assembles the experiment page.
    menu = QMenu(combo)
    actions = []
    for channel in channels:
        action = QAction(channel, parent)
        action.setCheckable(True)
        action.toggled.connect(update_text_cb)
        actions.append(action)
        if not scrollable:
            menu.addAction(action)

    setattr(parent, menu_attr, menu)
    setattr(parent, actions_attr, actions)
    combo.showPopup = show_menu_cb

    if actions:
        first = [a for a in actions if a.text() == default] or actions
        first[0].setChecked(True)
    else:
        combo.lineEdit().clear()

    if scrollable:
        scroll = QScrollArea()
        scroll.setAccessibleName("Arduino output pins")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFixedSize(140, 240)
        pins = QWidget()
        layout = QVBoxLayout(pins)
        for action in actions:
            checkbox = QCheckBox(action.text(), pins)
            checkbox.setChecked(action.isChecked())
            checkbox.toggled.connect(action.setChecked)
            action.toggled.connect(
                lambda _, box=checkbox, pin=action: box.setChecked(pin.isChecked())
            )
            layout.addWidget(checkbox)
        scroll.setWidget(pins)
        panel = QWidgetAction(menu)
        panel.setDefaultWidget(scroll)
        menu.addAction(panel)


def show_channel_menu(menu, combo):
    """Show the multi-channel dropdown menu aligned to the bottom-left of combo."""
    menu.exec(combo.mapToGlobal(combo.rect().bottomLeft()))


def update_channel_selector_text(combo, actions, selected):
    """Update combo text with selected channels, keeping at least one checked when available."""
    if not any(action.isChecked() for action in actions) and actions:
        actions[0].setChecked(True)
        selected = [actions[0].text()]

    combo.lineEdit().setText(", ".join(selected))


def _update_arduino_combo(combo, channels, *, default=None):
    previous = combo.currentText()
    if [combo.itemText(i) for i in range(combo.count())] == channels:
        return
    blocked = combo.blockSignals(True)
    try:
        combo.clear()
        combo.addItems(channels)
        target = (
            previous
            if previous in channels
            else (default if default in channels else (channels[0] if channels else ""))
        )
        if target:
            combo.setCurrentText(target)
    finally:
        combo.blockSignals(blocked)
    if combo.currentText() != previous:
        combo.currentTextChanged.emit(combo.currentText())


def _update_arduino_menu(
    widget,
    combo,
    channels,
    show_cb,
    update_cb,
    menu_attr,
    actions_attr,
    *,
    default=None,
    scrollable=False,
):
    old_actions = getattr(widget, actions_attr, [])
    if [a.text() for a in old_actions] == channels:
        return
    selected = [a.text() for a in old_actions if a.isChecked()]
    old_menu = getattr(widget, menu_attr, None)
    setup_channel_selector(
        widget,
        combo,
        channels,
        show_cb,
        update_cb,
        menu_attr,
        actions_attr,
        default=default,
        scrollable=scrollable,
    )
    kept = [ch for ch in selected if ch in channels]
    if kept:
        for action in getattr(widget, actions_attr):
            action.setChecked(action.text() in kept)
        update_cb()
    if old_menu is not None:
        old_menu.deleteLater()
    for action in old_actions:
        action.deleteLater()


def apply_arduino_board_pins(widget, board):
    """Filter an Arduino form's AI/AO channel selectors to the pins of the detected board."""
    from pydaq.utils.arduino_boards import board_pins

    ai, digital, pwm = board_pins(board)
    if hasattr(widget, "channel_actions"):
        is_input = widget.uses_input_channels
        channels = ai if is_input else pwm
        widget.available_channels = list(channels)
        _update_arduino_menu(
            widget,
            widget.channel_combo,
            channels,
            widget._show_channel_menu,
            widget._update_channel_text,
            "channel_menu",
            "channel_actions",
            scrollable=not is_input,
        )
        return
    if hasattr(widget, "available_ai_channels"):
        widget.available_ai_channels = list(ai)
        if hasattr(widget, "ai_actions"):
            _update_arduino_menu(
                widget,
                widget.ai_channel_combo,
                ai,
                widget._show_ai_menu,
                widget._update_ai_text,
                "ai_menu",
                "ai_actions",
            )
        elif hasattr(widget, "ai_channel_combo"):
            _update_arduino_combo(widget.ai_channel_combo, ai, default="A0")
    if hasattr(widget, "available_ao_channels"):
        # Only a digital step can use pins without PWM support.
        source = getattr(widget, "signal_source_combo", None)
        pwm_only = source is None or source.currentData() != "step"
        outputs = pwm if pwm_only else digital
        widget.available_ao_channels = list(outputs)
        default_ao = (outputs[0] if board else ARDUINO_DEFAULT_PWM_PIN) if pwm_only else None
        if hasattr(widget, "ao_actions"):
            _update_arduino_menu(
                widget,
                widget.ao_channel_combo,
                outputs,
                widget._show_ao_menu,
                widget._update_ao_text,
                "ao_menu",
                "ao_actions",
                default=default_ao,
                scrollable=True,
            )
        elif hasattr(widget, "ao_channel_combo"):
            _update_arduino_combo(widget.ao_channel_combo, outputs, default=default_ao)


def apply_filter_config(widget, data):
    """Store digital filter parameters emitted by the filter configuration dialog."""
    widget.filter = data["filter"]
    widget.filter_settings = dict(data)

    # The legacy signal key carries the order entered in the editor.
    widget.orderfir = int(data["numtaps_fir"])
    widget.cutofffir = float(data["Cutoff"])
    widget.fc1 = float(data["Fc1"])
    widget.fc2 = float(data["Fc2"])
    widget.design = data["design"]
    widget.type = data["type"]
    widget.fr = data["fr"]

    # IIR parameters
    widget.orderiir = int(data["numtaps_iir"])
    widget.cutoffiir = float(data["Cutoff_iir"])
    widget.fc1_iir = float(data["Fc1_iir"])
    widget.fc2_iir = float(data["Fc2_iir"])
    widget.design_iir = data["design_iir"]
    widget.type_irr = data["type_iir"]
    widget.rp = float(data["rp"])
    widget.rs = float(data["rs"])


class FirOrderError(ValueError):
    """The requested order cannot realize the selected FIR response."""


def design_filter(config, fs, *, preview=False):
    """Use the same coefficients for the editor, Arduino and NI-DAQ."""
    fir = config.filter == "FIR"
    kind = config.type if fir else config.type_irr
    order = config.orderfir if fir else config.orderiir
    if fir and order < 1:
        raise FirOrderError("Enter a positive FIR order.")
    if fir and kind in ("highpass", "bandstop") and order % 2:
        raise FirOrderError(f"FIR {kind} requires an even order to pass the Nyquist frequency.")
    if preview and not 1 <= order <= (8192 if fir else 32):
        raise ValueError("Order outside the interactive preview range.")
    if kind in ("bandpass", "bandstop"):
        cutoff = [config.fc1, config.fc2] if fir else [config.fc1_iir, config.fc2_iir]
    else:
        cutoff = config.cutofffir if fir else config.cutoffiir
    wn = np.asarray(cutoff) / (0.5 * fs)
    if fir:
        numtaps = order + 1
        windows = {
            "Blackman": "blackman",
            "Hamming": "hamming",
            "Hann": "hann",
            "Bartlett-Hann": "barthann",
            "Kaiser": ("kaiser", 5.0),
            "Gauss": ("gaussian", max(1.0, numtaps / 6.0)),
        }
        return signal.firwin(
            numtaps, wn, window=windows.get(config.design, config.design), pass_zero=kind
        )
    if config.design_iir == "Chebyshev Type I":
        return signal.cheby1(order, config.rp, wn, btype=kind)
    if config.design_iir == "Chebyshev Type II":
        return signal.cheby2(order, config.rs, wn, btype=kind)
    if config.design_iir == "Butterworth":
        return signal.butter(order, wn, btype=kind)
    return signal.ellip(order, config.rp, config.rs, wn, btype=kind)


def filter_phase_data(frequency, response, magnitude):
    """Break the wrapped phase curve at jumps and effectively zero gain."""
    phase = np.angle(response, deg=True)
    phase[~np.isfinite(magnitude) | (magnitude <= 1e-12)] = np.nan
    wraps = np.flatnonzero(np.abs(np.diff(phase)) > 180) + 1
    return np.insert(frequency, wraps, frequency[wraps]), np.insert(phase, wraps, np.nan)


def add_filter_phase_panel(plot, frequency_panel):
    phase_panel = plot.add_panel("phase", ylabel="Phase (°)", link_x_to=frequency_panel)
    # Add the label after the plot style disables automatic SI scaling.
    axis = phase_panel.getAxis("bottom")
    axis.setLabel("Frequency (Hz)", color=axis.textPen().color().name())
    phase_panel.setDownsampling(auto=False)
    curve = plot.add_curve("phase", "phase", label="Phase")
    curve.setData([], [], connect="finite", antialias=True)


def plot_frequency_response(widget, use_selected_channels_for_iir=True, data_acquisition_obj=None):
    """Plot original and filtered frequency spectra for each acquired channel."""
    if not widget.fr:
        return

    is_fir = widget.filter == "FIR"
    if (
        data_acquisition_obj is not None
        and isinstance(getattr(data_acquisition_obj, "time_var", None), dict)
        and any(data_acquisition_obj.time_var.values())
    ):
        ch_list = list(data_acquisition_obj.channels)
        ni_clock = getattr(data_acquisition_obj, "ni_timing", None)
        if ni_clock and (
            ni_clock.error
            or ni_clock.dropped
            or not ni_clock.regular(data_acquisition_obj.time_var[ch_list[0]])
        ):
            show_error("Irregular sampling. Repeat acquisition before frequency analysis.")
            return
        if getattr(data_acquisition_obj, "timing", None) and not data_acquisition_obj.timing.valid:
            show_error("Irregular sampling. Repeat acquisition before frequency analysis.")
            return
        x = np.column_stack(
            [np.asarray(data_acquisition_obj.time_var[ch], dtype=float) for ch in ch_list]
        )
        y2 = np.column_stack(
            [np.asarray(data_acquisition_obj.data[ch], dtype=float) for ch in ch_list]
        )
        y = np.column_stack(
            [np.asarray(data_acquisition_obj.data_filtered[ch], dtype=float) for ch in ch_list]
        )
    else:
        base_path = str(getattr(widget, "last_saved_path", None) or widget.path_line_edit.text())
        x = np.loadtxt(os.path.join(base_path, "time.dat"))
        y = np.loadtxt(os.path.join(base_path, "data_filtered.dat"))
        y2 = np.loadtxt(os.path.join(base_path, "data.dat"))

    if x.size < 2 or x.shape[0] < 2:
        show_error(
            "The frequency response needs at least two samples. Increase the session duration."
        )
        return

    if x.ndim == 1:
        x = x.reshape(-1, 1)
    if y.ndim == 1:
        y = y.reshape(-1, 1)
    if y2.ndim == 1:
        y2 = y2.reshape(-1, 1)

    num_channels = y2.shape[1]
    intervals = np.diff(x, axis=0)
    ts = float(np.median(intervals))
    if ts <= 0 or not np.all(np.abs(intervals - ts) <= max(16e-6, 0.1 * ts)):
        show_error("Irregular sampling. Repeat acquisition before frequency analysis.")
        return
    fs = 1 / ts

    b, a = (widget.fir_coeff, 1.0) if is_fir else (widget.b, widget.a)
    response_f, response = signal.freqz(b, a, worN=512, fs=fs)
    channels_selected = (
        widget.get_selected_channels() if (is_fir or use_selected_channels_for_iir) else None
    )

    def spectrum(column):
        magnitude = np.abs(np.fft.rfft(column))[: len(column) // 2]
        if is_fir:
            # Percent of the peak; a constant zero signal has no peak to divide by
            peak = magnitude.max()
            magnitude = magnitude / peak * 100 if peak > 0 else magnitude
        return magnitude

    freqs = np.fft.rfftfreq(y2.shape[0], 1 / fs)[: y2.shape[0] // 2]
    win = RealtimePlotWindow(title="PYDAQ - Frequency Response", size=(900, 840))
    unit = "Magnitude (%)" if is_fir else "Magnitude"
    win.plot_widget.add_panel("orig", ylabel=unit, title="Original signal")
    win.plot_widget.add_panel("filt", ylabel=unit, title="Filtered signal", link_x_to="orig")
    win.plot_widget.add_panel("filter", ylabel="Gain", title="Filter response", link_x_to="orig")
    add_filter_phase_panel(win.plot_widget, "orig")
    magnitude = np.abs(response)
    linear = {"filter": (response_f, magnitude)}
    for i in range(num_channels):
        if channels_selected is not None:
            ch_name = channels_selected[i] if i < len(channels_selected) else f"CH {i}"
        else:
            ch_name = (
                widget.channels[i]
                if hasattr(widget, "channels") and i < len(widget.channels)
                else f"CH {i}"
            )
        linear[f"orig:{ch_name}"] = (freqs, spectrum(y2[:, i]))
        linear[f"filt:{ch_name}"] = (freqs, spectrum(y[:, i]))
        win.plot_widget.add_curve("orig", f"orig:{ch_name}", label=ch_name)
        win.plot_widget.add_curve("filt", f"filt:{ch_name}", label=ch_name)
    win.plot_widget.add_curve("filter", "filter", label="|H(f)|")
    win.plot_widget.update_curve("phase", *filter_phase_data(response_f, response, magnitude))

    def draw(decibels):
        for curve_id, (f, magnitude) in linear.items():
            # Floor at 1e-12 so silent bins stay finite in dB
            values = 20 * np.log10(np.maximum(magnitude, 1e-12)) if decibels else magnitude
            win.plot_widget.update_curve(curve_id, f, values)
        for name in ("orig", "filt"):
            win.plot_widget.set_panel_ylabel(name, "Magnitude (dB)" if decibels else unit)
        win.plot_widget.set_panel_ylabel("filter", "Gain (dB)" if decibels else "Gain")

    bar = win.findChild(QToolBar)
    decibels = bar.addAction("dB")
    bar.insertAction(next(a for a in bar.actions() if a.text() == "Save PNG…"), decibels)
    decibels.setCheckable(True)
    decibels.toggled.connect(draw)
    draw(False)
    win.show_blocking()
    return win


def with_details(message, error):
    """Append the actual error to a generic configuration message."""
    detail = str(error).replace("[PYDAQ] ", "").strip()
    return f"{message}\n\nDetails: {detail}" if detail else message


def add_prbs_levels(config, low, high, *, limits=(-10, 10)):
    """Add the PRBS low and high output levels to the excitation dialog; each stays on its side of the other."""
    from PySide6.QtWidgets import QDoubleSpinBox, QLabel

    grid = config.ui.prbs_tb_var_in.parentWidget().layout()
    row = grid.rowCount()
    config.prbs_levels = []
    for offset, (name, text, value) in enumerate(
        (("low_in", "Low level (V)", low), ("high_in", "High level (V)", high))
    ):
        spin = QDoubleSpinBox(
            config.ui.prbs_tb_var_in.parentWidget(), decimals=3, singleStep=0.1, suffix=" V"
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
    import warnings

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton, QSizePolicy, QVBoxLayout

    from pydaq.utils.excitation import generate_excitation
    from pydaq.utils.timing import sample_count

    from .realtime_plot import RealtimePlotWidget

    panel = QVBoxLayout()
    panel.setAlignment(Qt.AlignTop)
    apply = config.findChild(QPushButton, "applySettings")
    config.layout().removeWidget(config.context)
    config.context.setFixedWidth(350)
    config.context.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Maximum)
    config.context.setMaximumHeight(125)
    panel.addWidget(config.context)
    config.preview = RealtimePlotWidget(parent=config)
    config.preview.add_panel("prbs", ylabel="Output (V)", xlabel="Time (s)")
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
    add_prbs_levels(config, low, high, limits=(0, 5) if arduino else (-10, 10))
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


_IDENTIFICATION_FIELDS = {
    "degree": "degree",
    "out_lag": "out_lag",
    "inp_lag": "inp_lag",
    "num_info_values": "num_info_val",
    "estimator": "estimator",
    "ext_lsq": "ext_lsq",
    "perc_value": "perc_value",
}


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


def _repopulate_channel_menu(parent, menu, combo, channels, update_text_cb, actions_attr):
    menu.clear()
    actions = []
    for channel in channels:
        action = QAction(channel, parent)
        action.setCheckable(True)
        action.toggled.connect(update_text_cb)
        menu.addAction(action)
        actions.append(action)

    setattr(parent, actions_attr, actions)
    if actions:
        actions[0].setChecked(True)
    else:
        combo.lineEdit().clear()


def refresh_nidaq_dual_channels(widget, nidaq_available, nidaqmx_module):
    """Refresh both AO and AI physical channel menus for the selected NI-DAQ device."""
    try:
        dev_name = widget.device_names[widget.device_type.index(widget.device_combo.currentText())]
        if nidaq_available:
            new_ao = nidaqmx_module.system.device.Device(dev_name).ao_physical_chans.channel_names
            new_ai = nidaqmx_module.system.device.Device(dev_name).ai_physical_chans.channel_names
        else:
            new_ao = []
            new_ai = []
    except Exception:
        new_ao = []
        new_ai = []

    widget.available_ao_channels = new_ao
    widget.available_ai_channels = new_ai

    _repopulate_channel_menu(
        widget,
        widget.ao_menu,
        widget.ao_channel_combo,
        widget.available_ao_channels,
        widget._update_ao_text,
        "ao_actions",
    )
    _repopulate_channel_menu(
        widget,
        widget.ai_menu,
        widget.ai_channel_combo,
        widget.available_ai_channels,
        widget._update_ai_text,
        "ai_actions",
    )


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
    simulate = True if widget.simulate_radio_group.checkedId() == -2 else False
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
