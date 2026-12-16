import os
import serial
import serial.tools.list_ports

from PySide6.QtWidgets import QWidget
from PySide6.QtGui import *
from PySide6.QtCore import *

from pydaq.utils.base import Base
from .error_window_gui import Error_window

from ..uis.ui_PyDAQ_pid_control_Arduino_widget import Ui_Arduino_PID_Control
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from ..guis.pid_control_window_dialog import PID_Control_Window_Dialog
from .gui_helpers import apply_pid_values, locate_directory, set_pid_parameter_fields_enabled, update_com_ports_combo, update_pid_type_fields, update_pid_unit_visibility

class PID_Control_Arduino_Widget(QWidget, Ui_Arduino_PID_Control):
    def __init__(self, *args):
        super(PID_Control_Arduino_Widget, self).__init__()
        self.setupUi(self)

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
        self.pushButton_confirm.released.connect(self.show_pid_equation)
        self.pushButton_start.clicked.connect(self.show_graph_window)
        self.path_folder_browse.released.connect(self.locate_path)
        # Setting the starting values for some widgets
        self.path_line_edit.setText(
            os.path.join(os.path.join(os.path.expanduser("~")), "Desktop")
        )   
        self.kp = 1.0
        self.ki = 0.0
        self.kd = 0.0
        # Available channels (Arduino logic)
        self.available_ai_channels = [f"A{i}" for i in range(6)]
        self.available_ao_channels = [f"D{i}" for i in range(2, 14)]

        # Updating combo boxes for single channel selection
        self.ai_channel_combo.clear()
        self.ao_channel_combo.clear()
        self.ai_channel_combo.addItems(self.available_ai_channels)
        self.ao_channel_combo.addItems(self.available_ao_channels)

    def update_com_ports(self):
        self.com_ports = update_com_ports_combo(self.comboBox_arduino)

# Condiction to show the line edit equation and unit
    def on_unit_change(self):
        update_pid_unit_visibility(self)

    def on_simulate_change(self):
        self.simulate = True if self.simulate_radio_group.checkedId() == -2 else False
        if self.simulate is False: #Simulate = False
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
        elif self.simulate is True: #Simulate = True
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

# Method to create a image and show the pid equation
    def show_pid_equation(self):
# Condiction to read only the inputs enable and set 'None' on desable inputs
        if self.doubleSpinBox_kp.isEnabled():
            self.kp = self.doubleSpinBox_kp.value()
        else:
            self.kp = None
        if self.doubleSpinBox_ki.isEnabled():
            self.ki = self.doubleSpinBox_ki.value()
        else:
            self.ki = None
        if self.doubleSpinBox_kd.isEnabled():
            self.kd = self.doubleSpinBox_kd.value()
        else:
            self.kd = None
        equation_parts = []
# Create a pid equation to show when the line edits are able
        if self.kp is not None:
            kp_display = f"{self.kp:.2f}"
            equation_parts.append(rf"{kp_display} \cdot e(t)")
        if self.ki is not None:
            ki_display = f"{self.ki:.2f}"
            equation_parts.append(rf"{ki_display} \int_{{0}}^{{t}} e(\tau) \, d\tau")
        if self.kd is not None:
            kd_display = f"{self.kd:.2f}"
            equation_parts.append(rf"{kd_display} \frac{{d}}{{dt}} e(t)")
        if not equation_parts:
            return
# Equation on latex
        latex = "u(t) = " + " + ".join(equation_parts)
# Figure created showing the equation, without axes
        fig = Figure(figsize=(9, 3), facecolor='#404040')
        ax = fig.add_subplot(111, facecolor='#404040')
        ax.text(0.5, 0.5, f"${latex}$", fontsize=15, ha='center', va='center', color='white')
        ax.axis('off')
        canvas = FigureCanvas(fig)
# Remove the widgets from central content layout in reverse and reset the widget from parents too        
        for i in reversed(range(self.image_layout.count())):
            widget_to_remove = self.image_layout.itemAt(i).widget()
            self.image_layout.removeWidget(widget_to_remove)
            widget_to_remove.setParent(None)
        self.image_layout.addWidget(canvas)        

# Create the pid control window
    def show_graph_window(self):
        try:
            self.simulate = True if self.simulate_radio_group.checkedId() == -2 else False
            # 1. Config Validation: Path
            if self.yes_save_radio.isChecked() and self.path_line_edit.text() == "":
                raise ValueError("[PYDAQ] Missing configuration: Empty save path.")
            self.path = self.path_line_edit.text()

            if self.simulate:
                self.channels = [" "]  # --- MOD --- simulation uses single virtual channel
                self.ao_channels = [" "]
                self.com_port = None
            else:
                # Single Channel Acquisition logic
                self.channels = [self.ai_channel_combo.currentText()]
                self.ao_channels = [self.ao_channel_combo.currentText()]

                if not self.channels[0] or not self.ao_channels[0]:
                     raise ValueError("[PYDAQ] Dimension mismatch: Please ensure device and channel are properly defined.")
                
                # 3. Config Validation: COM Port
                try:
                    self.com_port = serial.tools.list_ports.comports()[
                        self.com_ports.index(self.comboBox_arduino.currentText())
                    ].device
                except (ValueError, IndexError):
                    raise ValueError("[PYDAQ] Missing configuration: No valid COM port selected.")
                
                # 4. GUI-Level Firmware Verification (Fail Fast)
                tester = Base()
                tester.com_port = self.com_port
                try:
                    tester._open_serial()
                    firmware_ok = tester._verify_arduino_firmware()
                    tester.ser.close()
                except Exception:
                    firmware_ok = False
                    if hasattr(tester, 'ser') and tester.ser.is_open:
                        tester.ser.close()

                if not firmware_ok:
                    raise ValueError("[PYDAQ] PyDAQ Firmware not detected on this board! Please go to the top menu and click on 'Arduino - Firmware' to upload the correct code.")
                
            # 5. Remaining Parameters
            self.kp = self.doubleSpinBox_kp.value() if self.doubleSpinBox_kp.isEnabled() else None
            self.ki = self.doubleSpinBox_ki.value() if self.doubleSpinBox_ki.isEnabled() else None
            self.kd = self.doubleSpinBox_kd.value() if self.doubleSpinBox_kd.isEnabled() else None
            self.numerator = self.lineEdit_numerator.text()
            self.denominator = self.lineEdit_denominator.text()
            self.setpoint = self.doubleSpinBox_setpoint.value()
            self.getunit()
            self.equationvu = self.lineEdit_equationvu.text()
            self.equationuv = self.lineEdit_equationuv.text()
            self.period = self.doubleSpinBox_period.value()
            self.index = self.comboBox_type.currentIndex()
            self.save = True if self.save_radio_group.checkedId() == -2 else False
            print('Save? ', self.save)
            self.board = 'arduino'

            print(f"\n[PYDAQ] Opening PID Control Dialog ...")
            plot_window = PID_Control_Window_Dialog()
            plot_window.check_board(self.board, self.com_port, self.ao_channels, self.channels, None, self.simulate)
            plot_window.set_parameters(self.kp, self.ki, self.kd, self.index, self.numerator, self.denominator, self.setpoint, self.unit, self.equationvu, self.equationuv, self.period, self.path, self.save)
            plot_window.send_values.connect(self.update_values)
            plot_window.exec()

        except BaseException as e:
            # Standardized GUI Error Window
            import warnings
            err_msg = str(e)
            if err_msg: 
                warnings.warn(err_msg)

            error_w = Error_window()

            # Dynamic GUI Message routing
            if "Firmware" in err_msg:
                error_w.ui.confirm.setText("Firmware not detected on this board. Please go to the top menu and click on 'Arduino Firmware' to upload the correct code.")
            else:
                error_w.ui.confirm.setText("Missing configuration: Please ensure device, channels, and save path are properly defined.")
            error_w.exec()

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def update_values(self, value1, value2, value3, value4, value5):
        apply_pid_values(self, value1, value2, value3, value4, value5)

    def getunit(self):
        if self.comboBox_setpoint.currentIndex() != 2:
            self.unit = self.comboBox_setpoint.currentText()
        else:
            self.unit = self.lineEdit_unit.text()