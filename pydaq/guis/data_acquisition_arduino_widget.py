import warnings

from PySide6.QtWidgets import QWidget

from pydaq.utils.base import get_default_desktop_path

from ..data_acquisition import DataAcquisition
from ..guis.digital_filters_nidaq_widget import Digital_Filters_NIDAQ_Widget
from ..uis.ui_PyDAQ_data_acquisition_Arduino_widget import Ui_Arduino_DataAcquisition_W
from .error_window_gui import Error_window
from .gui_helpers import (
    ARDUINO_ANALOG_INPUTS,
    GuiSignals,
    apply_filter_config,
    design_filter,
    locate_directory,
    plot_frequency_response,
    setup_channel_selector,
    show_channel_menu,
    show_error,
    update_channel_selector_text,
    update_com_ports_combo,
    with_details,
)


class DataAcquisition_Arduino_Widget(QWidget, Ui_Arduino_DataAcquisition_W):
    uses_input_channels = True

    def __init__(self, *args):
        super(DataAcquisition_Arduino_Widget, self).__init__(*args)
        self.setupUi(self)

        # Connecting Signals
        self.reload_devices.released.connect(self.update_com_ports)
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_data_acquisition.released.connect(self.start_func_data_acquisition)
        self.signals = GuiSignals()
        self.label_warning.hide()
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)

        # Setting the starting values for some widgets
        self.update_com_ports()
        self.path_line_edit.setText(get_default_desktop_path())
        self.yes_radio.clicked.connect(self.openFilterWindow)
        self.filter = None

        # Channel selection
        self.available_channels = list(ARDUINO_ANALOG_INPUTS)
        self._setup_channel_selector()

    def _update_warning_label(self):
        if self.yes_rt_plot_radio.isChecked():
            self.label_warning.show()
        else:
            self.label_warning.hide()

    def openFilterWindow(self):
        self.filterWindow = Digital_Filters_NIDAQ_Widget()
        if getattr(self, "filter_settings", None):
            self.filterWindow.load(self.filter_settings)
        self.filterWindow.dataEntered.connect(self.update_values)
        self.filterWindow.show()

    def update_values(self, data):
        apply_filter_config(self, data)

    def update_com_ports(self):
        update_com_ports_combo(self.device_combo)

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def start_func_data_acquisition(self):  # Start getting data
        try:
            # Instantiating the DataAcquisition class
            g = DataAcquisition()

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
                firmware_ok = g._verify_timed_firmware()
                if not firmware_ok:
                    g._close_serial()
            except Exception:
                firmware_ok = False
                g._close_serial()

            if not firmware_ok:
                raise ValueError(
                    "[PYDAQ] PyDAQ Firmware not detected on this board! Open Tools > Hardware Setup to upload the firmware."
                )

            if hasattr(self, "adc_profile"):
                g.adc_profile = self.adc_profile.currentData()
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

            g.channels = self.get_selected_channels()
            fs = 1 / g.ts
            if getattr(getattr(g, "ser", None), "pydaq4", False):
                from pydaq.utils.arduino_blocks import scan_period

                tick = getattr(g.ser, "tick_us", 1.0)
                actual = scan_period(g.ts * 1e6, len(g.channels), tick, g.adc_profile)
                if actual:
                    fs = 1e6 / (actual * tick)

        except Exception as e:
            # Standardized GUI Error Window
            err_msg = str(e)
            if err_msg:
                warnings.warn(err_msg)

            error_w = Error_window()
            # Dynamic GUI Message routing based on the error type
            if "Firmware" in err_msg:
                error_w.ui.confirm.setText(
                    "Firmware not detected or outdated. Open Tools > Hardware Setup to upload the firmware."
                )
            else:
                error_w.ui.confirm.setText(
                    with_details(
                        "Missing configuration: Please ensure device, channel, and path are properly defined.",
                        e,
                    )
                )
            error_w.exec()

            # Use locals() check in case 'g' failed to instantiate
            if "g" in locals():
                g._close_serial()
                g.error_path = True

            return

        if not g.error_path:
            filter_coefs = None
            # 1. Check if we need to prepare filters before acquiring
            if not self.no_radio.isChecked() and self.filter is None:
                self.no_radio.setChecked(True)

            try:
                if not self.no_radio.isChecked():
                    filter_coefs = design_filter(self, fs)
                    if self.filter == "FIR":
                        self.fir_coeff = filter_coefs
                    else:
                        self.b, self.a = filter_coefs
            except ValueError as e:
                g._close_serial()
                warnings.warn(f"[PYDAQ] Invalid filter settings: {e}")
                show_error(
                    f"Invalid filter settings: {e}\n\nWith this sample period, cutoff frequencies must be "
                    f"increasing, above 0 and below {0.5 / self.Ts_in.value():g} Hz."
                )
                return

        try:
            success = g.data_acquisition_arduino(filter_coefs=filter_coefs)
        except ValueError as exc:
            show_error(with_details("Acquisition failed.", exc))
            return
        finally:
            g._close_serial()
        if g.acquisition_error is not None:
            show_error(with_details("Acquisition failed.", g.acquisition_error))
            return

        # 3. Handle the results
        if success:
            self.last_saved_path = getattr(g, "saved_path", None) or g.path
            self.signals.returned.emit(g)
            # Only call frequency response if filtering was active and successful
            if not self.no_radio.isChecked():
                self.frequency_response(g)
        else:
            # This will print if the firmware check failed or the user cancelled
            show_error("Acquisition failed or interrupted: no data was collected.")

    def frequency_response(self, data_acquisition_obj=None):
        plot_frequency_response(
            self, use_selected_channels_for_iir=True, data_acquisition_obj=data_acquisition_obj
        )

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
        return selected if selected else [self.available_channels[0]]
