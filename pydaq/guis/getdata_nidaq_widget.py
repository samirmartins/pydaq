import os
import warnings


from PySide6.QtWidgets import QWidget
from PySide6.QtGui import QAction
from pydaq.utils.base import NIDAQ_AVAILABLE, is_nidaq_available, TerminalConfiguration, nidaqmx, System

from scipy.signal import firwin

from ..uis.ui_PyDAQ_get_data_NIDAQ_widget import Ui_NIDAQ_GetData_W
from ..guis.digital_filters_nidaq_widget import Digital_Filters_NIDAQ_Widget

from ..get_data import GetData

from scipy.signal import butter, firwin, cheby1, cheby2, ellip
from .gui_helpers import GuiSignals, apply_filter_config, locate_directory, plot_frequency_response, populate_nidaq_info, reload_nidaq_devices, setup_channel_selector, show_channel_menu, show_error, update_channel_selector_text

class GetData_NIDAQ_Widget(QWidget, Ui_NIDAQ_GetData_W):
    def __init__(self, *args):
        super(GetData_NIDAQ_Widget, self).__init__()
        self.setupUi(self)

        # Gathering nidaq info
        self._nidaq_info()

        try:
            if NIDAQ_AVAILABLE and len(self.device_names) > 0:
                chan = nidaqmx.system.device.Device(
                    self.device_names[0]
                ).ai_physical_chans.channel_names
                defchan = chan[0]
            else:
                chan = []
                defchan = ""
        except BaseException:
            chan = []
            defchan = ""

        except BaseException:
            chan = ""
            defchan = ""

        # Setting the starting values for some widgets
        self.device_combo.addItems(self.device_type)
        self.available_channels = chan
        self._setup_channel_selector()

        self.path_line_edit.setText(
            os.path.join(os.path.join(os.path.expanduser("~")), "Desktop")
        )
        self.terminal_config_combo.addItems(["Diff", "RSE", "NRSE"])

        # Connecting Signals
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_get_data.released.connect(self.start_func_get_data)
        self.device_combo.currentIndexChanged.connect(self.update_channels)
        self.reload_devices.released.connect(self.reload_devices_handler)
        self.yes_radio.clicked.connect(self.openFilterWindow)
        self.filter = None
        self.signals = GuiSignals()
        self.label_warning.hide()
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)

    def _update_warning_label(self):
        if self.yes_rt_plot_radio.isChecked():
            self.label_warning.show()
        else:
            self.label_warning.hide()
    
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
        return selected if selected else (self.available_channels[:1] if self.available_channels else [])
            
    def openFilterWindow(self):
        self.filterWindow = Digital_Filters_NIDAQ_Widget()
        self.filterWindow.dataEntered.connect(self.update_values)
        self.filterWindow.show()
            
    def update_values(self, data):
        apply_filter_config(self, data)
     
    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def start_func_get_data(self):  # Start getting data
        
        # Safety lock: prevents dialog from opening if NI-DAQmx drivers are not found
        if not is_nidaq_available():
            warnings.warn("[PYDAQ] NI-DAQmx drivers not found! Cannot start hardware control.")
            show_error("NI-DAQmx drivers not found! Please install NI-MAX.")
            return

        try:
            # Instantiating the GetData class
            g = GetData()

            # Separating variables
            selected = self.get_selected_channels() 

            # Checking if a path was set
            if self.yes_save_radio.isChecked() and self.path_line_edit.text() == "":
                raise ValueError("[PYDAQ] Missing configuration: Empty save path.")

            g.path = self.path_line_edit.text()

            if selected:
                g.device = selected[0].split("/")[0]
                # Sending the list of channel names (e.g., ["ao0", "ao1"])
                g.channels = [ch.split("/")[1] for ch in selected]
            else:
                raise ValueError("[PYDAQ] Missing configuration: Please ensure device and channel are properly defined.")

            g.terminal = g.term_map[self.terminal_config_combo.currentText()]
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

        except BaseException as e :
            # Standardized GUI Error Window
            if str(e): # Only warn if there is a specific message
                warnings.warn(str(e))

            show_error("Missing configuration: Please ensure device, channel, and path are properly defined.")

            g.error_path = True
            return

        # this conditional checks if will have filter or not
        if not g.error_path:
            if not self.No_radio.isChecked() and self.filter is None:
                self.No_radio.setChecked(True)

            filter_coefs = None
            try:
                if not self.No_radio.isChecked():
                    fs = 1 / float(self.Ts_in.value())
                    if self.filter == 'FIR':
                    
                        fc_fir = self.cutofffir
                        numtaps_fir = self.orderfir
                        window_fir = self.design
                        type_fir = self.type
                    
                        if window_fir == 'Blackman':
                            window_fir = 'blackman'
                        
                        elif window_fir == 'Hamming':
                            window_fir = 'hamming'
                    
                        elif window_fir == 'Hann':
                            window_fir = 'hann'
                        
                        elif window_fir == 'Bartlett-Hann':
                            window_fir = 'barthann'
                        
                        elif window_fir == 'Kaiser':
                            window_fir = ('kaiser', 5.0)
                        
                        elif window_fir == 'Gauss':
                            window_fir = ('gaussian', max(1.0, numtaps_fir / 6.0))
                        
                        if type_fir in ['highpass', 'bandstop'] and numtaps_fir % 2 == 0:
                            warnings.warn(
                                f"[PYDAQ] FIR {type_fir} filter requires an odd order; "
                                f"adjusting order from {numtaps_fir} to {numtaps_fir + 1}."
                            )
                            numtaps_fir += 1

                        if type_fir == 'bandstop':
                            fc1 = self.fc1
                            fc2 = self.fc2
                            self.fir_coeff = firwin(numtaps_fir, [fc1/(0.5*fs), fc2/(0.5*fs)], window=window_fir, pass_zero='bandstop')

                        elif type_fir == 'bandpass':
                            fc1 = self.fc1
                            fc2 = self.fc2
                            self.fir_coeff = firwin(numtaps_fir, [fc1/(0.5*fs), fc2/(0.5*fs)], window=window_fir, pass_zero='bandpass')

                        else:
                            self.fir_coeff = firwin(numtaps_fir, fc_fir/(0.5*fs), window=window_fir, pass_zero=type_fir)
                        filter_coefs = self.fir_coeff
                
                    elif self.filter == 'IIR':
                        # Create the project of IIR filter
                        fc_iir = self.cutoffiir
                        numtaps_iir = self.orderiir
                        window_iir = self.design_iir
                        type_iir = self.type_irr
                        rp = self.rp 
                        rs = self.rs
                        if type_iir in ['bandpass', 'bandstop']:
                            wn_iir = [self.fc1_iir / (0.5 * fs), self.fc2_iir / (0.5 * fs)]
                        else:
                            wn_iir = fc_iir / (0.5 * fs)
                    
                        if window_iir == 'Chebyshev Type I':
                            self.b, self.a = cheby1(numtaps_iir, rp, wn_iir, btype=type_iir)
                        
                        elif window_iir == 'Chebyshev Type II':
                            self.b, self.a = cheby2(numtaps_iir, rs, wn_iir, btype=type_iir)
                        
                        elif window_iir == 'Butterworth':
                            self.b, self.a = butter(numtaps_iir, wn_iir, btype=type_iir)
                        
                        elif window_iir == 'Elliptic':
                            self.b, self.a = ellip(numtaps_iir, rp, rs, wn_iir, btype=type_iir)
                        filter_coefs = (self.b, self.a)
            except ValueError as e:
                warnings.warn(f"[PYDAQ] Invalid filter settings: {e}")
                show_error(
                    f"Invalid filter settings: {e}\n\nWith this sample period, cutoff frequencies must be "
                    f"increasing, above 0 and below {0.5 / self.Ts_in.value():g} Hz."
                )
                return

            if g.get_data_nidaq(filter_coefs=filter_coefs):
                self.signals.returned.emit(g)
                if not self.No_radio.isChecked():
                    self.frequency_response(g)
            else:
                show_error("Acquisition failed or interrupted: no data was collected.")

    def _nidaq_info(self):
        populate_nidaq_info(self, NIDAQ_AVAILABLE, nidaqmx)

    def update_channels(self):
        
        try:
            dev_name = self.device_names[
                self.device_type.index(self.device_combo.currentText())
            ]
            
            if NIDAQ_AVAILABLE:
                new_ai_channels = nidaqmx.system.device.Device(dev_name).ai_physical_chans.channel_names
            else:
                new_ai_channels = []
        except BaseException:
            new_ai_channels = []

        self.available_channels = new_ai_channels

        # Recreate the channel menu
        self.channel_menu.clear()
        self.channel_actions = []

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

    def reload_devices_handler(self):
        reload_nidaq_devices(self)

    def frequency_response(self, getdata_obj=None):
        plot_frequency_response(self, use_selected_channels_for_iir=True, getdata_obj=getdata_obj)
    
    