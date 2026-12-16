from pydaq.utils.base import get_default_desktop_path
import os
import warnings

from PySide6.QtWidgets import QWidget

from ..uis.ui_PyDAQ_get_data_Arduino_widget import Ui_Arduino_GetData_W
from ..guis.digital_filters_nidaq_widget import Digital_Filters_NIDAQ_Widget
from .error_window_gui import Error_window
from ..get_data import GetData

from scipy.signal import butter, firwin, cheby1, cheby2, ellip

from .gui_helpers import GuiSignals, apply_filter_config, locate_directory, plot_frequency_response, setup_channel_selector, show_channel_menu, show_error, update_channel_selector_text, update_com_ports_combo

class GetData_Arduino_Widget(QWidget, Ui_Arduino_GetData_W): 
    def __init__(self, *args):
        super(GetData_Arduino_Widget, self).__init__()
        self.setupUi(self) 

        # Connecting Signals
        self.reload_devices.released.connect(self.update_com_ports)
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_get_data.released.connect(self.start_func_get_data)
        self.signals = GuiSignals()
        self.label_warning.hide()
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)

        # Setting the starting values for some widgets
        self.update_com_ports()
        self.path_line_edit.setText(
            get_default_desktop_path()
        )
        self.yes_radio.clicked.connect(self.openFilterWindow)
        self.filter = None

        # Channel selection
        self.available_channels = [f"A{i}" for i in range(6)]
        self._setup_channel_selector()

    def _update_warning_label(self):
        if self.yes_rt_plot_radio.isChecked():
            self.label_warning.show()
        else:
            self.label_warning.hide()
            
    def openFilterWindow(self):
        self.filterWindow = Digital_Filters_NIDAQ_Widget()
        self.filterWindow.dataEntered.connect(self.update_values)
        self.filterWindow.show()

    def update_values(self, data):
        apply_filter_config(self, data)

    def update_com_ports(self):
        update_com_ports_combo(self.device_combo)

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def start_func_get_data(self):  # Start getting data

        try:
            # Instantiating the GetData class
            g = GetData()

            # Checking if a path was set
            if self.yes_save_radio.isChecked() and self.path_line_edit.text() == "":
                raise ValueError("[PYDAQ] Missing configuration: Empty save path.")

            g.path = self.path_line_edit.text()

            # Getting the values from the GUI
            g.com_port = self.device_combo.currentData()
            if not g.com_port:
                raise ValueError("[PYDAQ] Missing configuration: No valid COM port selected.")

            try:
                g._open_serial()
                firmware_ok = g._verify_arduino_firmware()
                g.ser.close() # CRITICAL: Release the port for the actual acquisition thread!
            except Exception:
                firmware_ok = False
                if hasattr(g, 'ser') and g.ser.is_open:
                    g.ser.close()

            if not firmware_ok:
                raise ValueError("[PYDAQ] PyDAQ Firmware not detected on this board! Please go to the top menu and click on 'Arduino - Upload Firmware' to upload the correct code.")

            g.ts = self.Ts_in.value()
            g.session_duration = self.sesh_dur_in.value()
            if self.yes_rt_plot_radio.isChecked(): # Assumindo que 'yes_radio' agora significa 'Real time'
                g.plot_mode = 'realtime'
            elif self.yes_ate_plot_radio.isChecked(): # Supondo que você criou um radio button com este nome
                g.plot_mode = 'end'
            else: # self.No_radio.isChecked()
                g.plot_mode = 'no'
            g.save = True if self.save_radio_group.checkedId() == -2 else False

            # Restarting variables
            g.data = []
            g.time_var = []
            g.error_path = False

            g.channels = self.get_selected_channels()

        except BaseException as e :
            # Standardized GUI Error Window
            err_msg = str(e)
            if err_msg: 
                warnings.warn(err_msg)

            error_w = Error_window()
            # Dynamic GUI Message routing based on the error type
            if "Firmware" in err_msg:
                error_w.ui.confirm.setText("Firmware not detected on this board. Please go to the top menu and click on 'Arduino - Upload Firmware' to upload the correct code.")
            else:
                error_w.ui.confirm.setText("Missing configuration: Please ensure device, channel, and path are properly defined.")
            error_w.exec()

            # Use locals() check in case 'g' failed to instantiate
            if 'g' in locals():
                g.error_path = True

            return

        if not g.error_path:
            filter_coefs = None
            fs = 1 / float(self.Ts_in.value())

            # 1. Check if we need to prepare filters before acquiring
            if not self.no_radio.isChecked() and self.filter is None:
                self.no_radio.setChecked(True)

            try:
                if not self.no_radio.isChecked():
                    if self.filter == 'FIR':
                        # FIR filter configuration
                        fc_fir = self.cutofffir
                        numtaps_fir = self.orderfir
                        window_fir = self.design
                        type_fir = self.type
                    
                        # Normalize window names for scipy
                        window_map = {
                            'Blackman': 'blackman', 'Hamming': 'hamming',
                            'Hann': 'hann', 'Bartlett-Hann': 'barthann',
                            'Kaiser': ('kaiser', 5.0),
                            'Gauss': ('gaussian', max(1.0, numtaps_fir / 6.0)),
                        }
                        window_fir = window_map.get(window_fir, window_fir)

                        if type_fir in ['highpass', 'bandstop'] and numtaps_fir % 2 == 0:
                            warnings.warn(
                                f"[PYDAQ] FIR {type_fir} filter requires an odd order; "
                                f"adjusting order from {numtaps_fir} to {numtaps_fir + 1}."
                            )
                            numtaps_fir += 1

                        if type_fir in ['bandstop', 'bandpass']:
                            filter_coefs = firwin(numtaps_fir, [self.fc1/(0.5*fs), self.fc2/(0.5*fs)], 
                                                  window=window_fir, pass_zero=type_fir)
                        else:
                            filter_coefs = firwin(numtaps_fir, fc_fir/(0.5*fs), 
                                                  window=window_fir, pass_zero=type_fir)
                        self.fir_coeff = filter_coefs # Store for frequency_response

                    elif self.filter == 'IIR':
                        # IIR filter configuration
                        if self.type_irr in ['bandpass', 'bandstop']:
                            wn_iir = [self.fc1_iir / (0.5 * fs), self.fc2_iir / (0.5 * fs)]
                        else:
                            wn_iir = self.cutoffiir / (0.5 * fs)

                        if self.design_iir == 'Chebyshev Type I':
                            self.b, self.a = cheby1(self.orderiir, self.rp, wn_iir, btype=self.type_irr)
                        elif self.design_iir == 'Chebyshev Type II':
                            self.b, self.a = cheby2(self.orderiir, self.rs, wn_iir, btype=self.type_irr)
                        elif self.design_iir == 'Butterworth':
                            self.b, self.a = butter(self.orderiir, wn_iir, btype=self.type_irr)
                        elif self.design_iir == 'Elliptic':
                            self.b, self.a = ellip(self.orderiir, self.rp, self.rs, wn_iir, btype=self.type_irr)
                    
                        filter_coefs = (self.b, self.a)
            except ValueError as e:
                warnings.warn(f"[PYDAQ] Invalid filter settings: {e}")
                show_error(
                    f"Invalid filter settings: {e}\n\nWith this sample period, cutoff frequencies must be "
                    f"increasing, above 0 and below {0.5 / self.Ts_in.value():g} Hz."
                )
                return

        success = g.get_data_arduino(filter_coefs=filter_coefs)

        # 3. Handle the results
        if success:
            self.signals.returned.emit(g)
            # Only call frequency response if filtering was active and successful
            if not self.no_radio.isChecked():
                self.frequency_response(g)
        else:
            # This will print if the firmware check failed or the user cancelled
            show_error("Acquisition failed or interrupted: no data was collected.")

    def frequency_response(self, getdata_obj=None):
        plot_frequency_response(self, use_selected_channels_for_iir=True, getdata_obj=getdata_obj)
    
    
    def _setup_channel_selector(self):
        setup_channel_selector(
            self, self.channel_combo, self.available_channels,
            self._show_channel_menu, self._update_channel_text,
            'channel_menu', 'channel_actions',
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
