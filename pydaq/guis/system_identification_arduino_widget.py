from functools import cached_property

from PySide6.QtWidgets import QWidget

from pydaq.utils.base import get_default_desktop_path

from ..uis.ui_PyDAQ_system_identification_Arduino_widget import Ui_Arduino_SystemIdentification_W
from .error_window_gui import Error_window
from .gui_helpers import (
    ARDUINO_ANALOG_INPUTS,
    ARDUINO_DEFAULT_PWM_PIN,
    ARDUINO_PWM_PINS,
    GuiSignals,
    identification_model_arguments,
    locate_directory,
    open_prbs_config_dialog,
    open_sysident_config_dialog,
    show_error,
    update_com_ports_combo,
    with_details,
)
from .prbs_config_widget import PRBSConfig_W
from .system_identification_settings_widget import SysIdentConfig_W


class SystemIdentification_Arduino_Widget(QWidget, Ui_Arduino_SystemIdentification_W):
    def __init__(self, *args):
        super(SystemIdentification_Arduino_Widget, self).__init__(*args)
        self.setupUi(self)
        self.signals = GuiSignals()

        # Connecting signals
        self.config_signal_button.released.connect(self.open_sig_config)
        self.system_settings_button.released.connect(self.open_sysident_config)
        self.reload_devices.released.connect(self.update_com_ports)
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_system_identification.released.connect(self.start_func_system_identification)
        self.label_warning.hide()
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)

        from .excitation_editor import install_excitation_menu

        install_excitation_menu(self, self.inp_signal_combo)

        # Logic parameters
        self.signal_bits = 6
        self.prbs_low, self.prbs_high = 0.0, 5.0
        self.signal_seed = 100
        self.signal_var_tb = 1
        self.automatic_prbs = True
        self.degree = 2
        self.out_lag = 3
        self.inp_lag = 3
        self.num_info_val = 6
        self.estimator = "LeastSquares"
        self.ext_lsq = False
        self.perc_value = 30

        self.update_com_ports()
        self.path_line_edit.setText(get_default_desktop_path())

        # Available channels (Arduino logic: PWM pins for output, first available selected)
        self.available_ai_channels = list(ARDUINO_ANALOG_INPUTS)
        self.available_ao_channels = list(ARDUINO_PWM_PINS)

        # Updating combo boxes for single channel selection
        self.ao_channel_combo.clear()
        self.ai_channel_combo.clear()

        self.ao_channel_combo.addItems(self.available_ao_channels)
        self.ao_channel_combo.setCurrentText(ARDUINO_DEFAULT_PWM_PIN)
        self.ao_channel_combo.setMaxVisibleItems(8)
        self.ai_channel_combo.addItems(self.available_ai_channels)

    @cached_property
    def estimators_handle_dict(self):
        from ..system_identification import ESTIMATORS

        return {name: name for name in ESTIMATORS}

    def _update_warning_label(self):
        if self.yes_rt_plot_radio.isChecked():
            self.label_warning.show()
        else:
            self.label_warning.hide()

    def update_com_ports(self):
        update_com_ports_combo(self.device_combo)

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def open_sig_config(self):
        open_prbs_config_dialog(self, PRBSConfig_W)

    def open_sysident_config(self):
        open_sysident_config_dialog(self, SysIdentConfig_W)

    def start_func_system_identification(self):  # Start getting model
        try:
            # Instantiating the SystemIdentification class
            from ..system_identification import SystemIdentification
            from .gui_helpers import apply_identification_prbs

            g = SystemIdentification(**identification_model_arguments(self))
            apply_identification_prbs(self, g)
            g._validate_identification_options()

            # 1. Config Validation: Path
            if self.yes_save_radio.isChecked() and self.path_line_edit.text() == "":
                raise ValueError("[PYDAQ] Missing configuration: Empty save path.")

            # 2. Single Channel Acquisition logic
            ao_ch = self.ao_channel_combo.currentText()
            ai_ch = self.ai_channel_combo.currentText()

            g.path = self.path_line_edit.text()

            g.channels = [ai_ch]
            g.ao_channels = [ao_ch]

            if not ao_ch or not ai_ch:
                raise ValueError(
                    "[PYDAQ] Dimension mismatch: Please ensure device and channel are properly defined."
                )

            # 3. Config Validation: COM Port
            g.com_port = self.device_combo.currentData()
            if not g.com_port:
                raise ValueError("[PYDAQ] Missing configuration: No valid COM port selected.")

            # 4. GUI-Level Firmware Verification (Fail Fast)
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

            # 5. Remaining Parameters
            g.ts = self.Ts_in.value()
            if hasattr(self, "adc_profile"):
                g.adc_profile = self.adc_profile.currentData()
            g.start_save_time = self.save_time_in.value()
            g.session_duration = self.sesh_dur_in.value()
            if self.yes_rt_plot_radio.isChecked():  # Real-time plotting mode
                g.plot_mode = "realtime"
            elif self.yes_ate_plot_radio.isChecked():
                g.plot_mode = "end"
            else:  # self.No_radio.isChecked()
                g.plot_mode = "no"
            g.save = True if self.save_radio_group.checkedId() == -2 else False

            g.prbs_bits = self.signal_bits
            g.ao_min, g.ao_max = self.prbs_low, self.prbs_high
            g.prbs_seed = self.signal_seed
            g.var_tb = self.signal_var_tb

            # Restarting variables
            g.data = []
            g.time_var = []
            g.out_read = []
            g.error_path = False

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
                    "Dimension mismatch: Number of selected channels incorrect."
                )
            elif "Firmware" in err_msg:
                error_w.ui.confirm.setText(
                    "Firmware not detected or outdated. Open Tools > Hardware Setup to upload the firmware."
                )
            else:
                error_w.ui.confirm.setText(
                    with_details(
                        "Missing configuration: Please ensure device, channels, and save path are properly defined.",
                        e,
                    )
                )
            error_w.exec()

            # Use locals() check in case 'g' failed to instantiate
            if "g" in locals():
                g._close_serial()
                g.error_path = True
            return  # Exit function to prevent execution

        # Execute
        if not g.error_path:
            # Calling data aquisition method
            try:
                mode = getattr(self, "identification_mode", None)
                if mode is not None and mode.currentData() == "live":
                    from .live_identification import run_live_identification

                    run_live_identification(
                        g, "arduino", identification_model_arguments(self), self.window()
                    )
                else:
                    g.system_identification_arduino()
            except (ValueError, OSError) as exc:
                show_error(with_details("System Identification could not start.", exc))
                return
            finally:
                g._close_serial()
            if g.identification_error:
                show_error(f"The model could not be identified: {g.identification_error}.")
            else:
                self.signals.returned.emit(g)
