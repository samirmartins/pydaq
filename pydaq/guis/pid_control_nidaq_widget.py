import warnings

from PySide6.QtWidgets import QWidget

from pydaq.utils.base import NIDAQ_AVAILABLE, get_default_desktop_path, is_nidaq_available, nidaqmx

from ..guis.pid_control_window_dialog import PID_Control_Window_Dialog
from ..uis.ui_PyDAQ_pid_control_NIDAQ_widget import Ui_NIDAQ_PID_Control
from .gui_helpers import (
    GuiSignals,
    apply_pid_values,
    bind_pid_equation,
    check_ni_inputs,
    locate_directory,
    offer_ni_inputs,
    populate_nidaq_info,
    reload_nidaq_devices,
    selected_ni_inputs,
    set_pid_parameter_fields_enabled,
    show_error,
    update_pid_type_fields,
    update_pid_unit_visibility,
    with_details,
)
from .widget_common import launch_pid_dialog, refresh_nidaq_single_channels, validate_save_path


class PID_Control_NIDAQ_Widget(QWidget, Ui_NIDAQ_PID_Control):
    def __init__(self, *args, skip_device_scan=False):
        super().__init__()
        self.setupUi(self)  # Calling the functions
        self.reload_devices.clicked.connect(self.reload_devices_handler)
        self.device_combo.currentIndexChanged.connect(self.update_channels)
        if not skip_device_scan:
            self.reload_devices_handler()
        self.on_unit_change()
        self.comboBox_setpoint.currentIndexChanged.connect(self.on_unit_change)
        self.on_type_combo_changed(0)
        self.comboBox_type.currentIndexChanged.connect(self.on_type_combo_changed)
        self.on_simulate_change()
        self.simulate_radio_group.buttonClicked.connect(self.on_simulate_change)
        bind_pid_equation(self)
        self.pushButton_start.clicked.connect(self.show_graph_window)
        self.path_folder_browse.released.connect(self.locate_path)
        self.path_line_edit.setText(get_default_desktop_path())
        self.signals = GuiSignals()
        self.kp = 1.0
        self.ki = 0.0
        self.kd = 0.0
        if skip_device_scan:
            self.device_names, self.device_type = [], []
        else:
            self._nidaq_info()  # Gathering nidaq infos

        # Discover AO channels
        try:
            if NIDAQ_AVAILABLE and len(self.device_names) > 0:
                self.available_ao_channels = nidaqmx.system.device.Device(
                    self.device_names[0]
                ).ao_physical_chans.channel_names
            else:
                self.available_ao_channels = []
        except Exception:
            self.available_ao_channels = []

        # Discover AI channels
        try:
            if NIDAQ_AVAILABLE and len(self.device_names) > 0:
                self.available_ai_channels = nidaqmx.system.device.Device(
                    self.device_names[0]
                ).ai_physical_chans.channel_names
            else:
                self.available_ai_channels = []
        except Exception:
            self.available_ai_channels = []

        # Setup channel selectors for single channel
        self.ao_channel_combo.clear()
        self.ai_channel_combo.clear()
        self.ao_channel_combo.addItems(self.available_ao_channels)
        self.ai_channel_combo.addItems(self.available_ai_channels)

        self.terminal_config_combo.addItems(["Diff", "RSE", "NRSE"])
        offer_ni_inputs(self)
        self.terminal_config_combo.currentTextChanged.connect(
            lambda: offer_ni_inputs(self, selected_ni_inputs(self))
        )

    def on_unit_change(self):
        update_pid_unit_visibility(self)

    def on_simulate_change(self):
        self.simulate = True if self.simulate_radio_group.checkedId() == -2 else False
        if self.simulate is False:  # Simulate = False
            self.widget_ai_channel.show()
            self.widget_ao_channel.show()
            self.widget_nidaq.show()
            self.widget_terminal_config.show()
            self.label_ai_channel.show()
            self.label_ao_channel.show()
            self.label_nidaq.show()
            self.label_terminal.show()
            self.widget_polynomial.hide()
            self.label_system_equation.hide()
            self.label_i_polinomial.hide()
        elif self.simulate is True:  # Simulate = True
            self.widget_ai_channel.hide()
            self.widget_ao_channel.hide()
            self.widget_nidaq.hide()
            self.widget_terminal_config.hide()
            self.label_ai_channel.hide()
            self.label_ao_channel.hide()
            self.label_nidaq.hide()
            self.label_terminal.hide()
            self.widget_polynomial.show()
            self.label_system_equation.show()
            self.label_i_polinomial.show()

    def on_type_combo_changed(self, index):
        update_pid_type_fields(self, index)

    def enable_pid_parameters(self, kp_enabled, ki_enabled, kd_enabled):
        set_pid_parameter_fields_enabled(self, kp_enabled, ki_enabled, kd_enabled)

    # Create the pid control window
    def show_graph_window(self):
        # Safety lock: prevents dialog from opening if NI-DAQmx drivers are not found
        if not self.simulate and not is_nidaq_available():
            warnings.warn(
                "[PYDAQ] NI-DAQmx drivers not found! Cannot start hardware control.", stacklevel=2
            )
            show_error("NI-DAQmx drivers not found! Please install NI-MAX.")
            return

        try:
            self.simulate = self.simulate_radio_group.checkedId() == -2
            self.path = validate_save_path(self)

            if self.simulate:
                self.channels = [" "]
                self.ao_channels = [" "]
                self.device = None
            else:
                ao_ch = self.ao_channel_combo.currentText()
                ai_ch = self.ai_channel_combo.currentText()

                if not ao_ch or not ai_ch:
                    raise ValueError("[PYDAQ] Dimension mismatch: Invalid channel format selected.")
                check_ni_inputs([ai_ch], self.terminal_config_combo.currentText())

                self.channels = [ai_ch.split("/")[1]]
                self.ao_channels = [ao_ch.split("/")[1]]
                self.device = ao_ch.split("/")[0]

            self.terminal = self.terminal_config_combo.currentText()
            launch_pid_dialog(
                self,
                PID_Control_Window_Dialog,
                board="nidaq",
                hardware_id=self.device,
                terminal=self.terminal,
            )

        except Exception as e:
            err_msg = str(e)
            if err_msg:
                warnings.warn(err_msg, stacklevel=2)

            show_error(
                with_details(
                    "Missing configuration: Please ensure device, channels, and save path are properly defined.",
                    e,
                )
            )

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def update_values(self, value1, value2, value3, value4, value5):
        apply_pid_values(self, value1, value2, value3, value4, value5)

    def getunit(self):
        if self.comboBox_setpoint.currentIndex() != 2:
            self.unit = self.comboBox_setpoint.currentText()
        else:
            self.unit = self.lineEdit_unit.text()

    def _nidaq_info(self):
        populate_nidaq_info(self, NIDAQ_AVAILABLE, nidaqmx)

    def update_channels(self):
        refresh_nidaq_single_channels(self, NIDAQ_AVAILABLE, nidaqmx)

    def reload_devices_handler(self):
        reload_nidaq_devices(self)
