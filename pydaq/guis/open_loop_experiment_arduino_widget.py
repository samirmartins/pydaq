import numpy as np
from PySide6.QtWidgets import QComboBox, QLabel, QLineEdit, QPushButton, QWidget

from pydaq.utils.base import get_default_desktop_path

from ..open_loop_experiment import OpenLoopExperiment
from ..uis.ui_PyDAQ_open_loop_experiment_Arduino_widget import Ui_Arduino_OpenLoopExperiment_W
from .error_window_gui import Error_window
from .gui_helpers import (
    ARDUINO_ANALOG_INPUTS,
    ARDUINO_DIGITAL_PINS,
    GuiSignals,
    locate_dat_file,
    locate_directory,
    setup_channel_selector,
    show_channel_menu,
    update_channel_selector_text,
    update_com_ports_combo,
    with_details,
)
from .signal_generation_sources import (
    SIGNAL_SOURCE_LABELS,
    generate_source_waveform,
    open_source_editor,
)


class OpenLoopExperiment_Arduino_Widget(QWidget, Ui_Arduino_OpenLoopExperiment_W):
    def __init__(self, *args):
        super(OpenLoopExperiment_Arduino_Widget, self).__init__(*args)
        self.setupUi(self)

        # Connecting Signals
        self.reload_devices.released.connect(self.update_com_ports)
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_open_loop_experiment.released.connect(self.start_func_open_loop_experiment)
        self.label_warning.hide()
        self.pidshow()
        self.pid_radio_group.buttonClicked.connect(self.pidshow)
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)
        self.signals = GuiSignals()

        # Setting the starting values for some widgets
        self.update_com_ports()
        self.path_line_edit.setText(get_default_desktop_path())

        # Available channels (Arduino logic)
        self.available_ai_channels = list(ARDUINO_ANALOG_INPUTS)
        self.available_ao_channels = list(ARDUINO_DIGITAL_PINS)

        self._setup_ai_selector()
        self._setup_ao_selector()

        # Open-Loop Experiment stimulus selector (Step default + file + built-in waveforms)
        self.signal_source_combo = QComboBox(self)
        self.signal_source_combo.setAccessibleName("Input signal")
        self.signal_source_combo.addItem("Step", "step")
        for key, label in SIGNAL_SOURCE_LABELS.items():
            self.signal_source_combo.addItem(label, key)
        self.signal_source_settings = {}
        self.stimulus_file_edit = QLineEdit(self)
        self.stimulus_file_edit.setPlaceholderText("Select stimulus file (.dat)")
        self.stimulus_file_browse = QPushButton("Browse", self)
        self.stimulus_file_browse.clicked.connect(
            lambda: locate_dat_file(self, self.stimulus_file_edit)
        )
        self.signal_summary_label = QLabel(self)
        self.signal_summary_label.setWordWrap(True)
        self.signal_config_button = QPushButton("Configure…", self)
        self.signal_config_button.clicked.connect(self.configure_signal_source)

    def configure_signal_source(self):
        return open_source_editor(
            self,
            self.Ts_in.value(),
            self.sesh_dur_in.value(),
            (0.0, 5.0),
            arduino=True,
            parent=self.window(),
        )

    def _update_warning_label(self):
        if self.yes_rt_plot_radio.isChecked():
            self.label_warning.show()
        else:
            self.label_warning.hide()

    def update_com_ports(self):
        update_com_ports_combo(self.device_combo)

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def start_func_open_loop_experiment(self):
        try:
            self.get_sintony_type()

            # Instantiating the OpenLoopExperiment class
            s = OpenLoopExperiment()

            # 1. Config Validation: Path
            if self.yes_save_radio.isChecked() and self.path_line_edit.text() == "":
                raise ValueError("[PYDAQ] Missing configuration: Empty save path.")
            s.path = self.path_line_edit.text()

            # 2. Config Validation: Channels & Dimensions
            s.channels = self.get_selected_ai()
            s.ao_channels = self.get_selected_ao()

            source_kind = self.signal_source_combo.currentData()
            s.calculate_pid = (source_kind == "step") and (self.pid_radio_group.checkedId() == -2)

            if s.calculate_pid:
                if len(s.channels) != 1 or len(s.ao_channels) != 1:
                    raise ValueError(
                        "[PYDAQ] Dimension mismatch: PID tuning requires exactly 1 AI channel and 1 AO channel (SISO)."
                    )

            if source_kind == "file":
                stim_path = self.stimulus_file_edit.text().strip()
                if not stim_path:
                    raise ValueError("[PYDAQ] Missing configuration: Select a stimulus file.")
                raw = np.loadtxt(stim_path, dtype=float)
                if raw.ndim == 2 and raw.shape[1] == 1:
                    raw = raw.ravel()
                if raw.ndim != 1 or raw.size < 2:
                    raise ValueError(
                        "[PYDAQ] Stimulus file must contain a 1D waveform with at least 2 samples."
                    )
                if np.any(raw < 0.0) or np.any(raw > 5.0):
                    raise ValueError("[PYDAQ] Arduino stimulus values must be within [0, 5] V.")
                s.input_signal = raw
            elif source_kind != "step":
                samples, _ = generate_source_waveform(
                    source_kind,
                    self.Ts_in.value(),
                    self.sesh_dur_in.value(),
                    (0.0, 5.0),
                    params=self.signal_source_settings.get(source_kind),
                    arduino=True,
                )
                s.input_signal = samples

            # 3. Config Validation: COM Port
            s.com_port = self.device_combo.currentData()
            if not s.com_port:
                raise ValueError("[PYDAQ] Missing configuration: No valid COM port selected.")

            # 4. GUI-Level Firmware Verification (Fail Fast)
            try:
                s._open_serial()
                firmware_ok = s._verify_timed_firmware()
                if not firmware_ok:
                    s._close_serial()
            except Exception:
                firmware_ok = False
                s._close_serial()

            if not firmware_ok:
                raise ValueError(
                    "[PYDAQ] PyDAQ Firmware not detected on this board! Open Tools > Hardware Setup to upload the firmware."
                )

            # 5. Remaining Parameters
            s.ts = self.Ts_in.value()
            if hasattr(self, "adc_profile"):
                s.adc_profile = self.adc_profile.currentData()
            s.session_duration = self.sesh_dur_in.value()
            s.step_time = self.step_on_s_in.value()
            if self.yes_rt_plot_radio.isChecked():
                s.plot_mode = "realtime"
            elif self.yes_ate_plot_radio.isChecked():
                s.plot_mode = "end"
            else:  # self.No_radio.isChecked()
                s.plot_mode = "no"
            s.save = True if self.save_radio_group.checkedId() == -2 else False

            s.sintony_type = self.sintony_type

            # Restarting variables
            self.time_var, self.input, self.output = [], [], []

            # Execute
            try:
                s.open_loop_experiment_arduino()
            finally:
                s._close_serial()
            self.signals.returned.emit(s)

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

            # Use locals() check in case 's' failed to instantiate
            if "s" in locals():
                s._close_serial()
                s.error_path = True
            return  # Exit function to prevent execution

    def pidshow(self):
        self.enabled = True if self.pid_radio_group.checkedId() == -2 else False
        if self.enabled is False:  # Simulate = False
            self.PID_comboBox.setEnabled(False)
        else:
            self.PID_comboBox.setEnabled(True)

    def get_sintony_type(self):
        if self.PID_comboBox.isEnabled():
            self.sintony_type = self.PID_comboBox.currentIndex()  # Can be 0, 1 or 2: P, PI or PID
        else:
            self.sintony_type = None  # None if disabled

    def _setup_ai_selector(self):
        setup_channel_selector(
            self,
            self.ai_channel_combo,
            self.available_ai_channels,
            self._show_ai_menu,
            self._update_ai_text,
            "ai_menu",
            "ai_actions",
        )

    def _show_ai_menu(self):
        show_channel_menu(self.ai_menu, self.ai_channel_combo)

    def _update_ai_text(self):
        update_channel_selector_text(self.ai_channel_combo, self.ai_actions, self.get_selected_ai())

    def get_selected_ai(self):
        selected = [a.text() for a in self.ai_actions if a.isChecked()]
        return selected if selected else [self.available_ai_channels[0]]

    def _setup_ao_selector(self):
        setup_channel_selector(
            self,
            self.ao_channel_combo,
            self.available_ao_channels,
            self._show_ao_menu,
            self._update_ao_text,
            "ao_menu",
            "ao_actions",
            scrollable=True,
        )

    def _show_ao_menu(self):
        show_channel_menu(self.ao_menu, self.ao_channel_combo)

    def _update_ao_text(self):
        update_channel_selector_text(self.ao_channel_combo, self.ao_actions, self.get_selected_ao())

    def get_selected_ao(self):
        selected = [a.text() for a in self.ao_actions if a.isChecked()]
        return selected if selected else [self.available_ao_channels[0]]
