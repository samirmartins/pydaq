import warnings
from functools import cached_property

from PySide6.QtWidgets import QWidget

from pydaq.utils.base import NIDAQ_AVAILABLE, get_default_desktop_path, is_nidaq_available, nidaqmx

from ..uis.ui_PyDAQ_system_identification_NIDAQ_widget import Ui_NIDAQ_SystemIdentification_W
from .error_window_gui import Error_window
from .gui_helpers import (
    GuiSignals,
    check_ni_inputs,
    identification_model_arguments,
    locate_directory,
    offer_ni_inputs,
    open_prbs_config_dialog,
    open_sysident_config_dialog,
    populate_nidaq_info,
    reload_nidaq_devices,
    selected_ni_inputs,
)
from .prbs_config_widget import PRBSConfig_W
from .system_identification_settings_widget import SysIdentConfig_W
from .widget_common import (
    populate_sysid_common,
    refresh_nidaq_single_channels,
    run_sysid_session,
    show_widget_start_error,
    validate_save_path,
)


class SystemIdentification_NIDAQ_Widget(QWidget, Ui_NIDAQ_SystemIdentification_W):
    def __init__(self, *args, skip_device_scan=False):
        super().__init__(*args)
        self.setupUi(self)
        self.signals = GuiSignals()

        # Gathering nidaq info
        if skip_device_scan:
            self.device_names, self.device_type = [], []
        else:
            self._nidaq_info()

        # Discover AO and AI channels
        try:
            self.available_ao_channels = nidaqmx.system.device.Device(
                self.device_names[0]
            ).ao_physical_chans.channel_names
            self.available_ai_channels = nidaqmx.system.device.Device(
                self.device_names[0]
            ).ai_physical_chans.channel_names
        except Exception:
            self.available_ao_channels = []
            self.available_ai_channels = []

        # Setting initial widget values
        self.device_combo.addItems(self.device_type)

        # Populate combo boxes with discovered channels
        self.ao_channel_combo.addItems(self.available_ao_channels)
        self.ai_channel_combo.addItems(self.available_ai_channels)

        self.path_line_edit.setText(get_default_desktop_path())

        self.terminal_config_combo.addItems(["Diff", "RSE", "NRSE"])
        offer_ni_inputs(self)
        self.terminal_config_combo.currentTextChanged.connect(
            lambda: offer_ni_inputs(self, selected_ni_inputs(self))
        )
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

        # Connecting signals
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_system_identification.released.connect(self.start_func_system_identification)
        self.device_combo.currentIndexChanged.connect(self.update_channels)
        self.reload_devices.released.connect(self.reload_devices_handler)
        self.config_signal_button.released.connect(self.open_sig_config)
        self.system_settings_button.released.connect(self.open_sysident_config)
        self.label_warning.hide()
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)

    @cached_property
    def estimators_handle_dict(self):
        from ..system_identification import ESTIMATORS

        return {name: name for name in ESTIMATORS}

    def _update_warning_label(self):
        if self.yes_rt_plot_radio.isChecked():
            self.label_warning.show()
        else:
            self.label_warning.hide()

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def open_sig_config(self):
        open_prbs_config_dialog(self, PRBSConfig_W)

    def open_sysident_config(self):
        open_sysident_config_dialog(self, SysIdentConfig_W)

    def start_func_system_identification(self):  # Start getting model
        if not is_nidaq_available():
            error_w = Error_window()
            warnings.warn(
                "[PYDAQ] NI-DAQmx drivers not found! Cannot start hardware acquisition.",
                stacklevel=2,
            )
            error_w.ui.confirm.setText(
                "NI-DAQmx drivers not found! Cannot start hardware acquisition."
            )
            error_w.exec()
            return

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

            if not ao_ch or not ai_ch:
                raise ValueError(
                    "[PYDAQ] Dimension mismatch: Please ensure device and channel are properly defined."
                )

            g.device = ao_ch.split("/")[0]
            g.channels = [ai_ch.split("/")[1]]
            g.ao_channels = [ao_ch.split("/")[1]]

            check_ni_inputs([ai_ch], self.terminal_config_combo.currentText())
            g.terminal = g.term_map[self.terminal_config_combo.currentText()]
            populate_sysid_common(self, g)

        except Exception as e:
            show_widget_start_error(e, Error_window, include_dimension=True, include_firmware=False)
            if g is not None:
                g.error_path = True
            return

        if not g.error_path:
            run_sysid_session(self, g, "nidaq", g.system_identification_nidaq)

    def _nidaq_info(self):
        populate_nidaq_info(self, NIDAQ_AVAILABLE, nidaqmx)

    def update_channels(self):
        refresh_nidaq_single_channels(self, NIDAQ_AVAILABLE, nidaqmx)

    def reload_devices_handler(self):
        reload_nidaq_devices(self)
