import os
import warnings
import serial
import serial.tools.list_ports

from PySide6.QtWidgets import QWidget
from pydaq.utils.signals import GuiSignals

from ..uis.ui_PyDAQ_step_response_Arduino_widget import Ui_Arduino_StepResponse_W
from .error_window_gui import Error_window

from ..step_response import StepResponse
from .gui_helpers import locate_directory, setup_channel_selector, show_channel_menu, update_channel_selector_text, update_com_ports_combo


class StepResponse_Arduino_Widget(QWidget, Ui_Arduino_StepResponse_W):
    def __init__(self, *args):
        super(StepResponse_Arduino_Widget, self).__init__()
        self.setupUi(self)

        # Connecting Signals
        self.reload_devices.released.connect(self.update_com_ports)
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_step_response.released.connect(self.start_func_step_response)
        self.label_warning.hide()
        self.pidshow()
        self.pid_radio_group.buttonClicked.connect(self.pidshow)
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)
        self.signals = GuiSignals()

        # Setting the starting values for some widgets
        self.update_com_ports()
        self.path_line_edit.setText(
            os.path.join(os.path.join(os.path.expanduser("~")), "Desktop")
        )

        # Available channels (Arduino logic)
        self.available_ai_channels = [f"A{i}" for i in range(6)]
        self.available_ao_channels = [f"D{i}" for i in range(0, 14)]

        self._setup_ai_selector()
        self._setup_ao_selector()

    def _update_warning_label(self):
        if self.yes_rt_plot_radio.isChecked():
            self.label_warning.show()
        else:
            self.label_warning.hide()
            
    def update_com_ports(self):
        self.com_ports = update_com_ports_combo(self.device_combo)

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def start_func_step_response(self):

        try:
            self.get_sintony_type()
            
            # Instantiating the StepResponse class
            s = StepResponse()

            # 1. Config Validation: Path
            if self.yes_save_radio.isChecked() and self.path_line_edit.text() == "":
                raise ValueError("[PYDAQ] Missing configuration: Empty save path.")
            s.path = self.path_line_edit.text()
            
            # 2. Config Validation: Channels & Dimensions
            s.channels = self.get_selected_ai()
            s.ao_channels = self.get_selected_ao()

            s.calculate_pid = True if self.pid_radio_group.checkedId() == -2 else False

            if s.calculate_pid:
                if len(s.channels) != 1 or len(s.ao_channels) != 1:
                    raise ValueError(
                        "[PYDAQ] Dimension mismatch: PID tuning requires exactly 1 AI channel and 1 AO channel (SISO)."
                    )

            # 3. Config Validation: COM Port
            try:
                s.com_port = serial.tools.list_ports.comports()[
                    self.com_ports.index(self.device_combo.currentText())
                ].name
                #s.com_port = serial.tools.list_ports.comports()[999].name # Test Error
            except (ValueError, IndexError):
                raise ValueError("[PYDAQ] Missing configuration: No valid COM port selected.")
            
            # 4. GUI-Level Firmware Verification (Fail Fast)
            try:
                s._open_serial()
                firmware_ok = s._verify_arduino_firmware()
                s.ser.close() # CRITICAL: Release the port for the actual acquisition thread!
            except Exception:
                firmware_ok = False
                if hasattr(s, 'ser') and s.ser.is_open:
                    s.ser.close()

            if not firmware_ok:
                raise ValueError("[PYDAQ] PyDAQ Firmware not detected on this board! Please go to the top menu and click on 'Arduino - Firmware' to upload the correct code.")
            
            # 5. Remaining Parameters
            s.ts = self.Ts_in.value()
            s.session_duration = self.sesh_dur_in.value()
            s.step_time = self.step_on_s_in.value()
            if self.yes_rt_plot_radio.isChecked(): 
                s.plot_mode = 'realtime'
            elif self.yes_ate_plot_radio.isChecked():
                s.plot_mode = 'end'
            else: # self.No_radio.isChecked()
                s.plot_mode = 'no'
            s.save = True if self.save_radio_group.checkedId() == -2 else False

            s.sintony_type =  self.sintony_type

            # Restarting variables
            self.time_var, self.input, self.output = [], [], []

            # Execute
            s.step_response_arduino()
            self.signals.returned.emit(s)

        except BaseException as e:
            # Standardized GUI Error Window
            import warnings
            err_msg = str(e)
            if err_msg: 
                warnings.warn(err_msg)

            error_w = Error_window()

            # Dynamic GUI Message routing
            if "Dimension mismatch" in err_msg:
                error_w.ui.confirm.setText("Dimension mismatch: Number of selected channels incorrect.")
            elif "Firmware" in err_msg:
                error_w.ui.confirm.setText("Firmware not detected on this board. Please go to the top menu and click on 'Arduino - Firmware' to upload the correct code.")
            else:
                error_w.ui.confirm.setText("Missing configuration: Please ensure device, channels, and save path are properly defined.")
            
            error_w.exec()
            
            # Use locals() check in case 's' failed to instantiate
            if 's' in locals():
                s.error_path = True
            return # Exit function to prevent execution

    def pidshow(self):
        self.enabled = True if self.pid_radio_group.checkedId() == -2 else False
        if self.enabled is False: #Simulate = False
            self.PID_comboBox.setEnabled(False)
        else:
            self.PID_comboBox.setEnabled(True)

    def get_sintony_type(self):
        if self.PID_comboBox.isEnabled():
            self.sintony_type = self.PID_comboBox.currentIndex() # Can be 0, 1 or 2: P, PI or PID
        else:
            self.sintony_type = None # None if disabled

    def _setup_ai_selector(self):
        setup_channel_selector(
            self, self.ai_channel_combo, self.available_ai_channels,
            self._show_ai_menu, self._update_ai_text,
            'ai_menu', 'ai_actions',
        )

    def _show_ai_menu(self):
        show_channel_menu(self.ai_menu, self.ai_channel_combo)

    def _update_ai_text(self):
        update_channel_selector_text(
            self.ai_channel_combo, self.ai_actions, self.get_selected_ai()
        )

    def get_selected_ai(self):
        selected = [a.text() for a in self.ai_actions if a.isChecked()]
        return selected if selected else [self.available_ai_channels[0]]
    
    def _setup_ao_selector(self):
        setup_channel_selector(
            self, self.ao_channel_combo, self.available_ao_channels,
            self._show_ao_menu, self._update_ao_text,
            'ao_menu', 'ao_actions',
        )

    def _show_ao_menu(self):
        show_channel_menu(self.ao_menu, self.ao_channel_combo)

    def _update_ao_text(self):
        update_channel_selector_text(
            self.ao_channel_combo, self.ao_actions, self.get_selected_ao()
        )

    def get_selected_ao(self):
        selected = [a.text() for a in self.ao_actions if a.isChecked()]
        return selected if selected else [self.available_ao_channels[0]]