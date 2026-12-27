import os

import numpy as np
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QLabel, QPushButton, QWidget

from pydaq.utils.base import get_default_desktop_path

from ..signal_generation import SignalGeneration
from ..uis.ui_PyDAQ_signal_generation_Arduino_widget import Ui_Arduino_SignalGeneration_W
from .error_window_gui import Error_window
from .gui_helpers import (
    ARDUINO_PWM_PINS,
    GuiSignals,
    locate_dat_file,
    setup_channel_selector,
    show_channel_menu,
    update_channel_selector_text,
    update_com_ports_combo,
    with_details,
)
from .signal_generation_sources import (
    generate_source_waveform,
    install_signal_source_menu,
    open_source_editor,
)


class SignalGeneration_Arduino_Widget(QWidget, Ui_Arduino_SignalGeneration_W):
    uses_input_channels = False

    def __init__(self, *args):
        super(SignalGeneration_Arduino_Widget, self).__init__(*args)
        self.setupUi(self)

        # Connecting Signals
        self.reload_devices.released.connect(self.update_com_ports)
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_signal_generation.released.connect(self.start_func_signal_generation)
        self.label_warning.hide()
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)
        self.signals = GuiSignals()

        # Setting the starting values for some widgets
        self.update_com_ports()
        self.path_line_edit.setText(os.path.join(get_default_desktop_path(), "data.dat"))

        # Channel selection: only PWM-capable pins (first available selected by default)
        self.available_channels = list(ARDUINO_PWM_PINS)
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

    def configure_signal_source(self):
        return open_source_editor(
            self,
            self.Ts_in.value(),
            self.signal_duration_in.value(),
            (0.0, 5.0),
            arduino=True,
            parent=self.window(),
        )

    def _update_warning_label(self):
        if self.yes_rt_plot_radio.isChecked():
            self.label_warning.show()
        else:
            self.label_warning.hide()

    def update_com_ports(self):
        update_com_ports_combo(self.device_combo)

    def locate_path(self):
        locate_dat_file(self, self.path_line_edit)

    def start_func_signal_generation(self):  # Start sending data
        try:
            # Instantiating the SignalGeneration class
            s = SignalGeneration()

            # Restarting time and data
            s.time_var, s.data = [], []

            # Passing the selected PWM pins (channels) to the backend
            s.channels = self.get_selected_channels()

            source_kind = self.signal_source_combo.currentData()
            if source_kind == "file":
                if self.path_line_edit.text() == "":
                    raise ValueError("[PYDAQ] Missing configuration: Empty data path")
                s.path = self.path_line_edit.text()
                s.data = self._prepare_data_matrix(s.path, s.channels)
            else:
                samples, _ = generate_source_waveform(
                    source_kind,
                    self.Ts_in.value(),
                    self.signal_duration_in.value(),
                    (0.0, 5.0),
                    params=self.signal_source_settings.get(source_kind),
                    arduino=True,
                )
                s.path = get_default_desktop_path()
                s.data = np.tile(samples.reshape(-1, 1), (1, len(s.channels))).tolist()
            if hasattr(self, "save_timestamps"):
                s.save = self.save_timestamps.isChecked()

            s.com_port = self.device_combo.currentData()
            if not s.com_port:
                raise ValueError("[PYDAQ] Missing configuration: No valid COM port selected.")

            try:
                s._open_serial()
                firmware_ok = s._verify_arduino_firmware()
                if not firmware_ok:
                    s._close_serial()
            except Exception:
                firmware_ok = False
                s._close_serial()

            if not firmware_ok:
                raise ValueError(
                    "[PYDAQ] PyDAQ Firmware not detected on this board! Open Tools > Hardware Setup to upload the firmware."
                )

            s.ts = self.Ts_in.value()
            if self.yes_rt_plot_radio.isChecked():
                s.plot_mode = "realtime"
            elif self.yes_ate_plot_radio.isChecked():
                s.plot_mode = "end"
            else:  # self.No_radio.isChecked()
                s.plot_mode = "no"
            s.error_path = False

        except Exception as e:
            # Standardized GUI Error Window
            import warnings

            err_msg = str(e)
            if err_msg:
                warnings.warn(err_msg)

            error_w = Error_window()

            # Dynamic GUI Message routing
            if "Dimension mismatch" in err_msg:
                error_w.ui.confirm.setText(
                    "Dimension mismatch: The number of selected channels does not match the data structure."
                )
            elif "Firmware" in err_msg:
                error_w.ui.confirm.setText(
                    "Firmware not detected on this board. Open Tools > Hardware Setup to upload the firmware."
                )
            else:
                error_w.ui.confirm.setText(
                    with_details(
                        "Missing configuration: Please ensure device, channel, and data path are properly defined.",
                        e,
                    )
                )

            error_w.exec()

            # Use locals() check in case 's' failed to instantiate
            if "s" in locals():
                s._close_serial()
                s.error_path = True
            return  # Exit function to prevent execution

        if not s.error_path:
            # Calling send data method
            try:
                s.signal_generation_arduino()
            finally:
                s._close_serial()
            self.signals.returned.emit(s)

    def _prepare_data_matrix(self, path, selected_channels):
        """
        Reads file and prepares a 2D matrix:
        - If file is 1D -> replicate column to all channels
        - If file is 2D -> each column must match a channel
        - Validates voltages within [0, 5] V (digital 0/5 V or PWM 0-255)
        """

        raw_data = np.loadtxt(path, dtype=float)
        n_channels = len(selected_channels)

        if raw_data.ndim == 1:
            data_matrix = np.tile(raw_data.reshape(-1, 1), (1, n_channels))
        elif raw_data.ndim == 2:
            if raw_data.shape[1] != n_channels:
                raise ValueError(
                    f"[PYDAQ] Dimension mismatch: Number of selected channels incorrect. "
                    f"File has {raw_data.shape[1]} columns, but {n_channels} channels were selected."
                )
            data_matrix = raw_data
        else:
            raise ValueError("[PYDAQ] Missing configuration: Unsupported file format.")

        if np.any(data_matrix < 0.0) or np.any(data_matrix > 5.0):
            raise ValueError("Data out of range [0, 5] V")

        return data_matrix.tolist()

    def _setup_channel_selector(self):
        setup_channel_selector(
            self,
            self.channel_combo,
            self.available_channels,
            self._show_channel_menu,
            self._update_channel_text,
            "channel_menu",
            "channel_actions",
            scrollable=True,
        )

    def _show_channel_menu(self):
        show_channel_menu(self.channel_menu, self.channel_combo)

    def _update_channel_text(self):
        update_channel_selector_text(
            self.channel_combo, self.channel_actions, self.get_selected_channels()
        )

    def get_selected_channels(self):
        selected = [a.text() for a in self.channel_actions if a.isChecked()]
        return selected if selected else [self.available_channels[0]]
