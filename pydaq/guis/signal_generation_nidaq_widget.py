import os
import warnings

import numpy as np
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QLabel, QPushButton, QWidget

from pydaq.utils.base import NIDAQ_AVAILABLE, get_default_desktop_path, is_nidaq_available, nidaqmx

from ..signal_generation import SignalGeneration
from ..uis.ui_PyDAQ_signal_generation_NIDAQ_widget import Ui_NIDAQ_SignalGeneration_W
from .error_window_gui import Error_window
from .gui_helpers import (
    GuiSignals,
    locate_dat_file,
    populate_nidaq_info,
    reload_nidaq_devices,
    setup_channel_selector,
    show_channel_menu,
    show_error,
    update_channel_selector_text,
    with_details,
)
from .signal_generation_sources import (
    generate_source_waveform,
    install_signal_source_menu,
    open_source_editor,
)


class SignalGeneration_NIDAQ_Widget(QWidget, Ui_NIDAQ_SignalGeneration_W):
    def __init__(self, *args):
        super().__init__(*args)
        self.setupUi(self)

        # Gathering nidaq info
        self._nidaq_info()

        try:
            self.available_channels = nidaqmx.system.device.Device(
                self.device_names[0]
            ).ao_physical_chans.channel_names
        except Exception:
            self.available_channels = []

        # Setting the starting values
        self.device_combo.addItems(self.device_type)

        self.path_line_edit.setText(os.path.join(get_default_desktop_path(), "data.dat"))

        self._setup_channel_selector()

        # Built-in waveform source controls (wired into the Workbench Signal Generation form)
        self.signal_source_combo = QComboBox(self)
        install_signal_source_menu(self, self.signal_source_combo)
        self.signal_duration_in = QDoubleSpinBox(self)
        self.signal_duration_in.setDecimals(2)
        self.signal_duration_in.setRange(0.01, 86400.0)
        self.signal_duration_in.setValue(10.0)
        self.signal_summary_label = QLabel(self)
        self.signal_summary_label.setWordWrap(True)
        self.signal_config_button = QPushButton("Configure…", self)
        self.signal_config_button.clicked.connect(self.configure_signal_source)

        # Connecting Signals
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_signal_generation.released.connect(self.start_func_signal_generation)
        self.device_combo.currentIndexChanged.connect(self.update_channels)
        self.reload_devices.released.connect(self.reload_devices_handler)
        self.label_warning.hide()
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)
        self.signals = GuiSignals()

    def configure_signal_source(self):
        return open_source_editor(
            self,
            self.Ts_in.value(),
            self.signal_duration_in.value(),
            (self.out_range_min_in.value(), self.out_range_max_in.value()),
            arduino=False,
            parent=self.window(),
        )

    def _update_warning_label(self):
        if self.yes_rt_plot_radio.isChecked():
            self.label_warning.show()
        else:
            self.label_warning.hide()

    def start_func_signal_generation(self):  # Start sending data
        # Safety lock: prevents dialog from opening if NI-DAQmx drivers are not found
        if not is_nidaq_available():
            warnings.warn(
                "[PYDAQ] NI-DAQmx drivers not found! Cannot start hardware control.", stacklevel=2
            )
            show_error("NI-DAQmx drivers not found! Please install NI-MAX.")
            return

        try:
            # Instantiating the SignalGeneration class
            s = SignalGeneration()

            s.ao_max = self.out_range_max_in.value()
            s.ao_min = self.out_range_min_in.value()

            # Separating variables
            selected = self.get_selected_channels()
            if selected:
                s.device = selected[0].split("/")[0]
                # Sending the list of channel names (e.g., ["ao0", "ao1"])
                s.channels = [ch.split("/")[1] for ch in selected]
            else:
                raise ValueError(
                    "[PYDAQ] Missing configuration: Please ensure device and channel are properly defined."
                )

            source_kind = self.signal_source_combo.currentData()
            if source_kind == "file":
                if self.path_line_edit.text() == "":
                    raise ValueError("[PYDAQ] Missing configuration: Empty data path.")
                s.path = self.path_line_edit.text()
                s.data = self._prepare_data_matrix_nidaq(
                    s.path,
                    s.channels,
                    s.ao_min,
                    s.ao_max,
                )
            else:
                samples, _ = generate_source_waveform(
                    source_kind,
                    self.Ts_in.value(),
                    self.signal_duration_in.value(),
                    (s.ao_min, s.ao_max),
                    params=self.signal_source_settings.get(source_kind),
                    arduino=False,
                )
                s.path = get_default_desktop_path()
                s.data = np.tile(samples.reshape(-1, 1), (1, len(s.channels)))
            if hasattr(self, "save_timestamps"):
                s.save = self.save_timestamps.isChecked()

            s.ts = self.Ts_in.value()
            if self.yes_rt_plot_radio.isChecked():
                s.plot_mode = "realtime"
            elif self.yes_ate_plot_radio.isChecked():
                s.plot_mode = "end"
            else:  # self.No_radio.isChecked()
                s.plot_mode = "no"
            s.error_path = False

        except Exception as e:
            err_msg = str(e)
            if err_msg:
                warnings.warn(err_msg, stacklevel=2)

            error_w = Error_window()

            # Dynamic GUI Message routing
            if "Dimension mismatch" in err_msg:
                error_w.ui.confirm.setText(
                    "Dimension mismatch: Number of selected channels incorrect."
                )
            else:
                error_w.ui.confirm.setText(
                    with_details(
                        "Missing configuration: Please ensure device, channel, and data path are properly defined.",
                        e,
                    )
                )

            error_w.exec()

            if "s" in locals():
                s.error_path = True
            return

        if not s.error_path:
            # Calling send data method
            s.signal_generation_nidaq()
            if s.ni_generation_expected is not None:
                self.signals.returned.emit(s)

    def locate_path(self):
        locate_dat_file(self, self.path_line_edit)

    def _nidaq_info(self):
        populate_nidaq_info(self, NIDAQ_AVAILABLE, nidaqmx)

    def update_channels(self):
        # Changing availables channels if device changes
        try:
            dev_name = self.device_names[self.device_type.index(self.device_combo.currentText())]

            if NIDAQ_AVAILABLE:
                new_ao_channels = nidaqmx.system.device.Device(
                    dev_name
                ).ao_physical_chans.channel_names
            else:
                new_ao_channels = []
        except Exception:
            new_ao_channels = []

        self.available_channels = new_ao_channels
        # Recreate the channel menu
        self.channel_menu.clear()
        self.channel_actions = []

        if not self.available_channels:
            self.channel_combo.lineEdit().setText("No analog output available")
            return

        for ch in self.available_channels:
            action = QAction(ch, self)
            action.setCheckable(True)
            action.toggled.connect(self._update_channel_text)
            self.channel_menu.addAction(action)
            self.channel_actions.append(action)

        # Select the first channel by default if available
        if self.channel_actions:
            self.channel_actions[0].setChecked(True)
        else:
            self.channel_combo.lineEdit().clear()

        self._update_channel_text()

    def reload_devices_handler(self):
        reload_nidaq_devices(self)

    def _prepare_data_matrix_nidaq(self, path, selected_channels, ao_min, ao_max):
        """
        Reads file and prepares a matrix for NIDAQ AO output.

        - 1D file → replicate to all selected channels
        - 2D file → columns must match number of selected channels
        - Validates range against ao_min and ao_max
        """

        raw_data = np.loadtxt(path)
        n_channels = len(selected_channels)

        # -----------------------------
        # Case 1: 1D
        # -----------------------------
        if raw_data.ndim == 1:
            data_matrix = np.tile(raw_data.reshape(-1, 1), (1, n_channels))

        # -----------------------------
        # Case 2: 2D
        # -----------------------------
        elif raw_data.ndim == 2:
            if raw_data.shape[1] != n_channels:
                raise ValueError(
                    f"[PYDAQ] Dimension mismatch: Number of selected channels incorrect. "
                    f"File has {raw_data.shape[1]} columns, but {n_channels} channels were selected."
                )
            data_matrix = raw_data

        else:
            raise ValueError("[PYDAQ] Missing configuration: Unsupported file format.")

        # -----------------------------
        # Range validation
        # -----------------------------
        if np.max(data_matrix) > ao_max or np.min(data_matrix) < ao_min:
            raise ValueError(f"Data out of range [{ao_min}, {ao_max}]")

        return data_matrix

    def _setup_channel_selector(self):
        setup_channel_selector(
            self,
            self.channel_combo,
            self.available_channels,
            self._show_channel_menu,
            self._update_channel_text,
            "channel_menu",
            "channel_actions",
        )

    def _show_channel_menu(self):
        show_channel_menu(self.channel_menu, self.channel_combo)

    def _update_channel_text(self):
        update_channel_selector_text(
            self.channel_combo, self.channel_actions, self.get_selected_channels()
        )

    def get_selected_channels(self):
        selected = [a.text() for a in self.channel_actions if a.isChecked()]
        return (
            selected
            if selected
            else (self.available_channels[:1] if self.available_channels else [])
        )
