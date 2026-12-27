from PySide6.QtWidgets import QWidget

from pydaq.utils.base import Base, get_default_desktop_path

from ..guis.pid_control_window_dialog import PID_Control_Window_Dialog
from ..uis.ui_PyDAQ_pid_control_Arduino_widget import Ui_Arduino_PID_Control
from .error_window_gui import Error_window
from .gui_helpers import (
    ARDUINO_ANALOG_INPUTS,
    ARDUINO_DEFAULT_PWM_PIN,
    ARDUINO_PWM_PINS,
    GuiSignals,
    apply_pid_values,
    bind_pid_equation,
    locate_directory,
    set_pid_parameter_fields_enabled,
    update_com_ports_combo,
    update_pid_type_fields,
    update_pid_unit_visibility,
)
from .widget_common import (
    launch_pid_dialog,
    show_widget_start_error,
    validate_save_path,
    verify_arduino_firmware,
)


class PID_Control_Arduino_Widget(QWidget, Ui_Arduino_PID_Control):
    def __init__(self, *args):
        super().__init__()
        self.setupUi(self)
        self.signals = GuiSignals()

        # Calling the functions
        self.update_com_ports()
        self.setWindowTitle("PYDAQ - PID Control Arduino")
        self.reload_devices.clicked.connect(self.update_com_ports)
        self.on_unit_change()
        self.comboBox_setpoint.currentIndexChanged.connect(self.on_unit_change)
        self.simulate_radio_group.buttonClicked.connect(self.on_simulate_change)
        self.on_simulate_change()
        self.on_type_combo_changed(0)
        self.comboBox_type.currentIndexChanged.connect(self.on_type_combo_changed)
        bind_pid_equation(self)
        self.pushButton_start.clicked.connect(self.show_graph_window)
        self.path_folder_browse.released.connect(self.locate_path)
        # Setting the starting values for some widgets
        self.path_line_edit.setText(get_default_desktop_path())
        self.kp = 1.0
        self.ki = 0.0
        self.kd = 0.0
        # Available channels (Arduino logic)
        self.available_ai_channels = list(ARDUINO_ANALOG_INPUTS)
        self.available_ao_channels = list(ARDUINO_PWM_PINS)

        # Updating combo boxes for single channel selection
        self.ai_channel_combo.clear()
        self.ao_channel_combo.clear()
        self.ai_channel_combo.addItems(self.available_ai_channels)
        self.ao_channel_combo.addItems(self.available_ao_channels)
        self.ao_channel_combo.setMaxVisibleItems(8)
        self.ao_channel_combo.setCurrentText(ARDUINO_DEFAULT_PWM_PIN)

    def update_com_ports(self):
        update_com_ports_combo(self.comboBox_arduino)

    # Condiction to show the line edit equation and unit
    def on_unit_change(self):
        update_pid_unit_visibility(self)

    def on_simulate_change(self):
        self.simulate = True if self.simulate_radio_group.checkedId() == -2 else False
        if self.simulate is False:  # Simulate = False
            self.widget_arduino.show()
            self.label_arduino.show()
            self.widget_polynomial.hide()
            self.label_system_equation.hide()
            self.label_i_polinomial.hide()
            self.ai_channel_combo.show()
            self.ao_channel_combo.show()
            self.label_ai_channel.show()
            self.label_ao_channel.show()
            self.widget_ai_channel.show()
            self.widget_ao_channel.show()
        elif self.simulate is True:  # Simulate = True
            self.widget_arduino.hide()
            self.label_arduino.hide()
            self.widget_polynomial.show()
            self.label_system_equation.show()
            self.label_i_polinomial.show()
            self.ai_channel_combo.hide()
            self.ao_channel_combo.hide()
            self.label_ai_channel.hide()
            self.label_ao_channel.hide()
            self.widget_ai_channel.hide()
            self.widget_ao_channel.hide()

    # Enable the pid parameters inputs
    def on_type_combo_changed(self, index):
        update_pid_type_fields(self, index)

    def enable_pid_parameters(self, kp_enabled, ki_enabled, kd_enabled):
        set_pid_parameter_fields_enabled(self, kp_enabled, ki_enabled, kd_enabled)

    # Create the pid control window
    def show_graph_window(self):
        try:
            self.simulate = self.simulate_radio_group.checkedId() == -2
            self.path = validate_save_path(self)

            if self.simulate:
                self.channels = [" "]
                self.ao_channels = [" "]
                self.com_port = None
            else:
                self.channels = [self.ai_channel_combo.currentText()]
                self.ao_channels = [self.ao_channel_combo.currentText()]

                if not self.channels[0] or not self.ao_channels[0]:
                    raise ValueError(
                        "[PYDAQ] Dimension mismatch: Please ensure device and channel are properly defined."
                    )

                self.com_port = self.comboBox_arduino.currentData()
                if not self.com_port:
                    raise ValueError("[PYDAQ] Missing configuration: No valid COM port selected.")

                tester = Base()
                tester.com_port = self.com_port
                verify_arduino_firmware(tester, close_after=True)

            launch_pid_dialog(
                self,
                PID_Control_Window_Dialog,
                board="arduino",
                hardware_id=self.com_port,
                terminal=None,
            )

        except Exception as e:
            show_widget_start_error(e, Error_window, include_dimension=False, include_firmware=True)

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def update_values(self, value1, value2, value3, value4, value5):
        apply_pid_values(self, value1, value2, value3, value4, value5)

    def getunit(self):
        if self.comboBox_setpoint.currentIndex() != 2:
            self.unit = self.comboBox_setpoint.currentText()
        else:
            self.unit = self.lineEdit_unit.text()
