import serial.tools.list_ports
from PySide6.QtWidgets import QFileDialog

from .error_window_gui import Error_window


def show_error(message):
    """Display an error dialog with the given message."""
    error_w = Error_window()
    error_w.ui.confirm.setText(message)
    error_w.exec()


def locate_directory(parent, line_edit, caption="Choose a folder to save the data file"):
    """Open a folder browser and populate line_edit with the chosen path."""
    output_folder_path = QFileDialog.getExistingDirectory(parent, caption=caption)
    if output_folder_path:
        line_edit.setText(output_folder_path.replace("/", "\\"))


def locate_dat_file(parent, line_edit, caption="Search for the data file"):
    """Open a .dat file browser and populate line_edit with the chosen path."""
    data_path = QFileDialog.getOpenFileName(
        parent,
        caption=caption,
        filter="DAT Files (*.dat);;All Files (*)",
    )[0]
    if data_path:
        line_edit.setText(data_path.replace("/", "\\"))


def update_com_ports_combo(combo):
    """Refresh a combo box with available serial port descriptions, preserving selection."""
    com_ports = [port.description for port in serial.tools.list_ports.comports()]
    selected = combo.currentText()

    combo.clear()
    combo.addItems(com_ports)
    index_current = combo.findText(selected)
    if index_current != -1:
        combo.setCurrentIndex(index_current)

    return com_ports


def populate_nidaq_info(widget, nidaq_available, nidaqmx_module):
    """Populate NI-DAQ device metadata attributes on a widget."""
    widget.device_names = []
    widget.device_categories = []
    widget.device_type = []

    if not nidaq_available:
        return

    widget.local_system = nidaqmx_module.system.System.local()
    for device in widget.local_system.devices:
        widget.device_names.append(device.name)
        widget.device_categories.append(device.product_category)
        widget.device_type.append(device.product_type)


def reload_nidaq_devices(widget):
    """Refresh a widget's NI-DAQ device combo box without triggering spurious channel updates."""
    widget._nidaq_info()
    widget.device_combo.currentIndexChanged.disconnect(widget.update_channels)
    widget.device_combo.clear()
    widget.device_combo.addItems(widget.device_type)
    widget.device_combo.currentIndexChanged.connect(widget.update_channels)
