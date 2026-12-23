from pydaq.utils.base import get_default_desktop_path
import os
import numpy as np

from PySide6.QtWidgets import QWidget
from ..uis.ui_PyDAQ_send_data_Arduino_widget import Ui_Arduino_SendData_W
from .error_window_gui import Error_window

from ..send_data import SendData
from .gui_helpers import with_details, ARDUINO_DIGITAL_PINS, GuiSignals, locate_dat_file, setup_channel_selector, show_channel_menu, update_channel_selector_text, update_com_ports_combo


class SendData_Arduino_Widget(QWidget, Ui_Arduino_SendData_W):
    def __init__(self, *args):
        super(SendData_Arduino_Widget, self).__init__(*args)
        self.setupUi(self)

        # Connecting Signals
        self.reload_devices.released.connect(self.update_com_ports)
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_send_data.released.connect(self.start_func_send_data)
        self.label_warning.hide()
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)
        self.signals = GuiSignals()

        # Setting the starting values for some widgets
        self.update_com_ports()
        self.path_line_edit.setText(
            os.path.join(get_default_desktop_path(), "data.dat")
        )
        
        # Channel selection
        # Assuming digital pins 2-13 for Arduino
        self.available_channels = list(ARDUINO_DIGITAL_PINS)
        self._setup_channel_selector()

    def _update_warning_label(self):
        if self.yes_rt_plot_radio.isChecked():
            self.label_warning.show()
        else:
            self.label_warning.hide()
            
    def update_com_ports(self):
        update_com_ports_combo(self.device_combo)

    def locate_path(self):
        locate_dat_file(self, self.path_line_edit)

    def start_func_send_data(self):  # Start sending data
        try:
            # Instantiating the SendData class
            s = SendData()

            # Restarting time and data
            s.time_var, s.data = [], []

            # Checking if a path was set
            if self.path_line_edit.text() == "":
                raise ValueError("[PYDAQ] Missing configuration: Empty data path")
            
            # Reading data from defined path and rearranjing it
            s.path = self.path_line_edit.text()
            if hasattr(self, "save_timestamps"):
                s.save = self.save_timestamps.isChecked()
            
            # Passing the selected digital pins (channels) to the backend
            s.channels = self.get_selected_channels()

            s.data = self._prepare_data_matrix(s.path, s.channels)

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
                raise ValueError("[PYDAQ] PyDAQ Firmware not detected on this board! Open Tools > Hardware Setup to upload the firmware.")

            s.ts = self.Ts_in.value()
            if self.yes_rt_plot_radio.isChecked():
                s.plot_mode = 'realtime'
            elif self.yes_ate_plot_radio.isChecked(): 
                s.plot_mode = 'end'
            else: # self.No_radio.isChecked()
                s.plot_mode = 'no'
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
                error_w.ui.confirm.setText("Dimension mismatch: The number of selected channels does not match the data structure.")
            elif "Firmware" in err_msg:
                error_w.ui.confirm.setText("Firmware not detected on this board. Open Tools > Hardware Setup to upload the firmware.")
            else:
                error_w.ui.confirm.setText(with_details("Missing configuration: Please ensure device, channel, and data path are properly defined.", e))
            
            error_w.exec()
            
            # Use locals() check in case 's' failed to instantiate
            if 's' in locals():
                s._close_serial()
                s.error_path = True
            return # Exit function to prevent execution

        if not s.error_path:
            # Calling send data method
            try:
                s.send_data_arduino()
            finally:
                s._close_serial()
            self.signals.returned.emit(s)

    def _prepare_data_matrix(self, path, selected_channels):
        """
        Reads file and prepares a 2D matrix:
        - If file is 1D → replicate column to all channels
        - If file is 2D → each column must match a channel
        - Binarizes values using 2.5V threshold
        """

        raw_data = np.loadtxt(path)
        n_channels = len(selected_channels)

        # ----------------------------------------
        # Case 1: 1D file
        # ----------------------------------------
        if raw_data.ndim == 1:
            raw_data = np.where(raw_data > 2.5, 5, 0)
            data_matrix = np.tile(raw_data.reshape(-1, 1), (1, n_channels))

        # ----------------------------------------
        # Case 2: 2D file
        # ----------------------------------------
        elif raw_data.ndim == 2:
            if raw_data.shape[1] != n_channels:
                raise ValueError(
                    f"[PYDAQ] Dimension mismatch: Number of selected channels incorrect. "
                    f"File has {raw_data.shape[1]} columns, but {n_channels} channels were selected."
                )

            raw_data = np.where(raw_data > 2.5, 5, 0)
            data_matrix = raw_data

        else:
            raise ValueError("[PYDAQ] Missing configuration: Unsupported file format.")

        return data_matrix.tolist()


    def _setup_channel_selector(self):
        setup_channel_selector(
            self, self.channel_combo, self.available_channels,
            self._show_channel_menu, self._update_channel_text,
            'channel_menu', 'channel_actions', scrollable=True,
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
