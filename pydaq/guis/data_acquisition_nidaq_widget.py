import warnings

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from pydaq.utils.base import NIDAQ_AVAILABLE, get_default_desktop_path, is_nidaq_available, nidaqmx

from ..data_acquisition import DataAcquisition
from ..guis.digital_filters_nidaq_widget import Digital_Filters_NIDAQ_Widget
from ..uis.ui_PyDAQ_data_acquisition_NIDAQ_widget import Ui_NIDAQ_DataAcquisition_W
from .gui_helpers import (
    GuiSignals,
    apply_filter_config,
    check_ni_inputs,
    design_filter,
    locate_directory,
    offer_ni_inputs,
    plot_frequency_response,
    populate_nidaq_info,
    reload_nidaq_devices,
    selected_ni_inputs,
    setup_channel_selector,
    show_channel_menu,
    show_error,
    update_channel_selector_text,
    with_details,
)


class DataAcquisition_NIDAQ_Widget(QWidget, Ui_NIDAQ_DataAcquisition_W):
    def __init__(self, *args):
        super().__init__(*args)
        self.setupUi(self)

        # Gathering nidaq info
        self._nidaq_info()

        try:
            if NIDAQ_AVAILABLE and len(self.device_names) > 0:
                chan = nidaqmx.system.device.Device(
                    self.device_names[0]
                ).ai_physical_chans.channel_names
            else:
                chan = []
        except Exception:
            chan = []

        # Setting the starting values for some widgets
        self.device_combo.addItems(self.device_type)
        self.available_channels = chan
        self._setup_channel_selector()

        self.path_line_edit.setText(get_default_desktop_path())
        self.terminal_config_combo.addItems(["Diff", "RSE", "NRSE"])
        offer_ni_inputs(self)
        self.terminal_config_combo.currentTextChanged.connect(
            lambda: offer_ni_inputs(self, selected_ni_inputs(self))
        )

        # Connecting Signals
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_data_acquisition.released.connect(self.start_func_data_acquisition)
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

    def openFilterWindow(self):
        self.filterWindow = Digital_Filters_NIDAQ_Widget()
        if getattr(self, "filter_settings", None):
            self.filterWindow.load(self.filter_settings)
        self.filterWindow.dataEntered.connect(self.update_values)
        self.filterWindow.show()

    def update_values(self, data):
        apply_filter_config(self, data)

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def start_func_data_acquisition(self):  # Start getting data
        # Safety lock: prevents dialog from opening if NI-DAQmx drivers are not found
        if not is_nidaq_available():
            warnings.warn(
                "[PYDAQ] NI-DAQmx drivers not found! Cannot start hardware control.", stacklevel=2
            )
            show_error("NI-DAQmx drivers not found! Please install NI-MAX.")
            return

        try:
            # Instantiating the DataAcquisition class
            g = DataAcquisition()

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
                raise ValueError(
                    "[PYDAQ] Missing configuration: Please ensure device and channel are properly defined."
                )

            check_ni_inputs(selected, self.terminal_config_combo.currentText())
            g.terminal = g.term_map[self.terminal_config_combo.currentText()]
            g.ts = self.Ts_in.value()
            g.session_duration = self.sesh_dur_in.value()
            if self.yes_rt_plot_radio.isChecked():  # Real-time plotting mode
                g.plot_mode = "realtime"
            elif self.yes_ate_plot_radio.isChecked():
                g.plot_mode = "end"
            else:  # self.No_radio.isChecked()
                g.plot_mode = "no"
            g.save = True if self.save_radio_group.checkedId() == -2 else False

            # Restarting variables
            g.data = []
            g.time_var = []
            g.error_path = False

        except Exception as e:
            # Standardized GUI Error Window
            if str(e):  # Only warn if there is a specific message
                warnings.warn(str(e), stacklevel=2)

            show_error(
                with_details(
                    "Missing configuration: Please ensure device, channel, and path are properly defined.",
                    e,
                )
            )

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
                    filter_coefs = design_filter(self, fs)
                    if self.filter == "FIR":
                        self.fir_coeff = filter_coefs
                    else:
                        self.b, self.a = filter_coefs
            except ValueError as e:
                warnings.warn(f"[PYDAQ] Invalid filter settings: {e}", stacklevel=2)
                show_error(
                    f"Invalid filter settings: {e}\n\nWith this sample period, cutoff frequencies must be "
                    f"increasing, above 0 and below {0.5 / self.Ts_in.value():g} Hz."
                )
                return

            if g.data_acquisition_nidaq(filter_coefs=filter_coefs):
                self.last_saved_path = getattr(g, "saved_path", None) or g.path
                self.signals.returned.emit(g)
                if not self.No_radio.isChecked():
                    self.frequency_response(g)
            else:
                show_error("Acquisition failed or interrupted: no data was collected.")

    def _nidaq_info(self):
        populate_nidaq_info(self, NIDAQ_AVAILABLE, nidaqmx)

    def update_channels(self):
        try:
            dev_name = self.device_names[self.device_type.index(self.device_combo.currentText())]

            if NIDAQ_AVAILABLE:
                new_ai_channels = nidaqmx.system.device.Device(
                    dev_name
                ).ai_physical_chans.channel_names
            else:
                new_ai_channels = []
        except Exception:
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
        offer_ni_inputs(self)

    def reload_devices_handler(self):
        reload_nidaq_devices(self)

    def frequency_response(self, data_acquisition_obj=None):
        plot_frequency_response(
            self, use_selected_channels_for_iir=True, data_acquisition_obj=data_acquisition_obj
        )
