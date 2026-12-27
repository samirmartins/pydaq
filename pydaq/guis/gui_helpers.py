import os

import serial.tools.list_ports
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QLineEdit,
    QMenu,
    QScrollArea,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from .error_window_gui import Error_window
from .realtime_plot import RealtimePlotWindow  # noqa: F401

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


def with_details(message, error):
    """Append the actual error to a generic configuration message."""
    detail = str(error).replace("[PYDAQ] ", "").strip()
    return f"{message}\n\nDetails: {detail}" if detail else message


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


# Re-exports preserving 100% backward compatibility for existing imports from gui_helpers.
from .control_gui_helpers import (  # noqa: E402, F401
    apply_lqr_matrices,
    apply_lqr_reference_values,
    apply_pid_values,
    auto_update_lqr_duration,
    bind_ddc_simulation_defaults,
    bind_pid_equation,
    configure_ddc_simulation_cycle,
    open_lqr_matrices_window,
    set_ddc_sample_period,
    set_pid_parameter_fields_enabled,
    update_lqr_plot_options,
    update_pid_type_fields,
    update_pid_unit_visibility,
)
from .filter_helpers import (  # noqa: E402, F401
    FirOrderError,
    add_filter_phase_panel,
    apply_filter_config,
    design_filter,
    filter_phase_data,
    plot_frequency_response,
)
from .prbs_helpers import (  # noqa: E402, F401
    add_prbs_levels,
    add_prbs_preview,
    apply_identification_prbs,
    identification_model_arguments,
    open_prbs_config_dialog,
    open_sysident_config_dialog,
)
