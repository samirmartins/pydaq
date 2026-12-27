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
    update_com_ports_combo,
)
from .prbs_config_widget import PRBSConfig_W
from .system_identification_settings_widget import SysIdentConfig_W
from .widget_common import (
    populate_sysid_common,
    run_sysid_session,
    show_widget_start_error,
    validate_save_path,
    verify_arduino_firmware,
)


class SystemIdentification_Arduino_Widget(QWidget, Ui_Arduino_SystemIdentification_W):
    def __init__(self, *args):
        super().__init__(*args)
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
        g = None
        try:
            from ..system_identification import SystemIdentification
            from .gui_helpers import apply_identification_prbs

            g = SystemIdentification(**identification_model_arguments(self))
            apply_identification_prbs(self, g)
            g._validate_identification_options()

            g.path = validate_save_path(self)

            ao_ch = self.ao_channel_combo.currentText()
            ai_ch = self.ai_channel_combo.currentText()
            g.channels = [ai_ch]
            g.ao_channels = [ao_ch]
            if not ao_ch or not ai_ch:
                raise ValueError(
                    "[PYDAQ] Dimension mismatch: Please ensure device and channel are properly defined."
                )

            g.com_port = self.device_combo.currentData()
            if not g.com_port:
                raise ValueError("[PYDAQ] Missing configuration: No valid COM port selected.")

            verify_arduino_firmware(g)

            if hasattr(self, "adc_profile"):
                g.adc_profile = self.adc_profile.currentData()
            populate_sysid_common(self, g)

        except Exception as e:
            show_widget_start_error(e, Error_window, include_dimension=True, include_firmware=True)
            if g is not None:
                g._close_serial()
                g.error_path = True
            return

        if not g.error_path:
            run_sysid_session(
                self, g, "arduino", g.system_identification_arduino, close_serial=True
            )
