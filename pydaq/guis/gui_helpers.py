import matplotlib.pyplot as plt
import numpy as np
import serial.tools.list_ports
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFileDialog, QMenu
from scipy import signal

from ..utils.base import ClickableLineEdit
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


def setup_channel_selector(
    parent, combo, channels, show_menu_cb, update_text_cb, menu_attr, actions_attr
):
    """Configure a combo box with a checkable multi-channel dropdown menu."""
    combo.setEditable(True)

    clickable_line = ClickableLineEdit()
    clickable_line.setReadOnly(True)
    clickable_line.setPlaceholderText("No channels available")
    clickable_line.clicked.connect(show_menu_cb)
    combo.setLineEdit(clickable_line)

    menu = QMenu(parent)
    actions = []
    for channel in channels:
        action = QAction(channel, parent)
        action.setCheckable(True)
        action.toggled.connect(update_text_cb)
        menu.addAction(action)
        actions.append(action)

    setattr(parent, menu_attr, menu)
    setattr(parent, actions_attr, actions)
    combo.showPopup = show_menu_cb

    if actions:
        actions[0].setChecked(True)
    else:
        combo.lineEdit().clear()


def show_channel_menu(menu, combo):
    """Show the multi-channel dropdown menu aligned to the bottom-left of combo."""
    menu.exec(combo.mapToGlobal(combo.rect().bottomLeft()))


def update_channel_selector_text(combo, actions, selected):
    """Update combo text with selected channels, keeping at least one checked when available."""
    if not any(action.isChecked() for action in actions) and actions:
        actions[0].setChecked(True)
        selected = [actions[0].text()]

    combo.lineEdit().setText(", ".join(selected))


def apply_filter_config(widget, data):
    """Store digital filter parameters emitted by the filter configuration dialog."""
    widget.filter = data["filter"]

    # FIR parameters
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
    widget.design_iir = data["design_iir"]
    widget.type_irr = data["type_iir"]
    widget.rp = int(data["rp"])
    widget.rs = int(data["rs"])


def plot_frequency_response(widget, use_selected_channels_for_iir=True):
    """Plot original and filtered frequency spectra for each acquired channel."""
    if widget.fr != True:
        return

    is_fir = widget.filter == "FIR"
    x = np.loadtxt(widget.path_line_edit.text() + "\\" + "time.dat")
    y = np.loadtxt(widget.path_line_edit.text() + "\\" + "data_filtered.dat")
    y2 = np.loadtxt(widget.path_line_edit.text() + "\\" + "data.dat")

    if is_fir and x.size < 2:
        print("⚠️ Insufficient data to plot frequency response.")
        return

    if x.ndim == 1:
        x = x.reshape(-1, 1)
    if y.ndim == 1:
        y = y.reshape(-1, 1)
    if y2.ndim == 1:
        y2 = y2.reshape(-1, 1)

    num_channels = y2.shape[1]
    ts = x[1, 0] - x[0, 0]
    fs = 1 / ts

    if is_fir:
        signal.freqz(widget.fir_coeff, 1.0, worN=None, fs=fs)
    else:
        signal.freqz(widget.b, widget.a, worN=None, fs=fs)

    dt = 1 / (fs * 2.5)
    channels_selected = widget.get_selected_channels() if (is_fir or use_selected_channels_for_iir) else None

    for i in range(num_channels):
        if channels_selected is not None:
            ch_name = channels_selected[i] if i < len(channels_selected) else f"CH {i}"
        else:
            ch_name = widget.channels[i] if hasattr(widget, "channels") and i < len(widget.channels) else f"CH {i}"

        orig_col = y2[:, i]
        filt_col = y[:, i]

        fft_data = np.fft.fft(orig_col)
        freqs = np.fft.fftfreq(len(orig_col), dt)
        fft_data_filtered = np.fft.fft(filt_col)

        positive_freqs = freqs[: len(freqs) // 2]
        fft_data_magnitude = np.abs(fft_data[: len(freqs) // 2])
        fft_data_filtered_magnitude = np.abs(fft_data_filtered[: len(freqs) // 2])

        if is_fir:
            orig_plot = (fft_data_magnitude / np.max(fft_data_magnitude)) * 100
            filt_plot = (fft_data_filtered_magnitude / np.max(fft_data_filtered_magnitude)) * 100
        else:
            orig_plot = fft_data_magnitude
            filt_plot = fft_data_filtered_magnitude

        plt.figure(figsize=(7, 5))

        plt.subplot(2, 1, 1)
        plt.plot(positive_freqs, orig_plot, label=f"FFT Original ({ch_name})", color="r")
        plt.title(f"Original Signal in Frequency - {ch_name}")
        plt.xlabel("Frequency (Hz)")
        plt.ylabel("Magnitude")
        plt.legend()
        plt.grid()

        plt.subplot(2, 1, 2)
        plt.plot(positive_freqs, filt_plot, label=f"FFT Filtered ({ch_name})", color="r")
        plt.title(f"Filtered Signal in Frequency - {ch_name}")
        plt.xlabel("Frequency (Hz)")
        plt.ylabel("Magnitude")
        plt.legend()
        plt.grid()

        plt.tight_layout()

    plt.show()
