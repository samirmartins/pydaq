import warnings

import numpy as np
from PySide6.QtWidgets import QComboBox, QLabel, QLineEdit, QPushButton, QWidget

from pydaq.utils.base import NIDAQ_AVAILABLE, get_default_desktop_path, is_nidaq_available, nidaqmx

from ..open_loop_experiment import OpenLoopExperiment
from ..uis.ui_PyDAQ_open_loop_experiment_NIDAQ_widget import Ui_NIDAQ_OpenLoopExperiment_W
from .error_window_gui import Error_window
from .gui_helpers import (
    GuiSignals,
    check_ni_inputs,
    locate_dat_file,
    locate_directory,
    offer_ni_inputs,
    populate_nidaq_info,
    refresh_nidaq_dual_channels,
    reload_nidaq_devices,
    selected_ni_inputs,
    setup_channel_selector,
    show_channel_menu,
    show_error,
    update_channel_selector_text,
    with_details,
)
from .signal_generation_sources import (
    SIGNAL_SOURCE_LABELS,
    generate_source_waveform,
    open_source_editor,
)


class OpenLoopExperiment_NIDAQ_Widget(QWidget, Ui_NIDAQ_OpenLoopExperiment_W):
    def __init__(self, *args):
        super().__init__(*args)
        self.setupUi(self)

        # Gathering nidaq info
        self._nidaq_info()

        # Discover AO channels
        try:
            self.available_ao_channels = nidaqmx.system.device.Device(
                self.device_names[0]
            ).ao_physical_chans.channel_names
        except Exception:
            self.available_ao_channels = []

        # Discover AI channels
        try:
            self.available_ai_channels = nidaqmx.system.device.Device(
                self.device_names[0]
            ).ai_physical_chans.channel_names
        except Exception:
            self.available_ai_channels = []

        # ----------------------------
        # Setting initial widget values
        # ----------------------------
        self.device_combo.addItems(self.device_type)

        self.path_line_edit.setText(get_default_desktop_path())

        self.terminal_config_combo.addItems(["Diff", "RSE", "NRSE"])
        offer_ni_inputs(self)
        self.terminal_config_combo.currentTextChanged.connect(
            lambda: offer_ni_inputs(self, selected_ni_inputs(self))
        )
        # Setup multichannel selectors
        self._setup_ao_selector()
        self._setup_ai_selector()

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

        # Connecting Signals
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_open_loop_experiment.released.connect(self.start_func_open_loop_experiment)
        self.device_combo.currentIndexChanged.connect(self.update_channels)
        self.label_warning.hide()
        self.pidshow()
        self.pid_radio_group.buttonClicked.connect(self.pidshow)
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)
        self.reload_devices.released.connect(self.reload_devices_handler)
        self.signals = GuiSignals()

    def configure_signal_source(self):
        low, high = sorted((self.step_range_min_in.value(), self.step_range_max_in.value()))
        if low >= high:
            low, high = 0.0, 5.0
        return open_source_editor(
            self,
            self.Ts_in.value(),
            self.sesh_dur_in.value(),
            (low, high),
            arduino=False,
            parent=self.window(),
        )

    def _update_warning_label(self):
        if self.yes_rt_plot_radio.isChecked():
            self.label_warning.show()
        else:
            self.label_warning.hide()

    def start_func_open_loop_experiment(self):
        # Safety lock: prevents dialog from opening if NI-DAQmx drivers are not found
        if not is_nidaq_available():
            warnings.warn(
                "[PYDAQ] NI-DAQmx drivers not found! Cannot start hardware control.", stacklevel=2
            )
            show_error("NI-DAQmx drivers not found! Please install NI-MAX.")
            return

        try:
            self.get_sintony_type()

            # Instantiating the OpenLoopExperiment class
            s = OpenLoopExperiment()

            # 1. Config Validation: Path
            if self.yes_save_radio.isChecked() and self.path_line_edit.text() == "":
                raise ValueError("[PYDAQ] Missing configuration: Empty save path.")
            s.path = self.path_line_edit.text()

            source_kind = self.signal_source_combo.currentData()
            s.calculate_pid = (source_kind == "step") and (self.pid_radio_group.checkedId() == -2)

            # 2. Config Validation: Channels & Dimensions
            selected_ao = self.get_selected_ao()
            selected_ai = self.get_selected_ai()

            if s.calculate_pid:
                if len(selected_ai) != 1 or len(selected_ao) != 1:
                    raise ValueError(
                        "[PYDAQ] Dimension mismatch: PID tuning requires exactly 1 AI channel and 1 AO channel (SISO)."
                    )

            # 3. Config Validation: Device & Channels
            if selected_ao and selected_ai:
                s.device = selected_ao[0].split("/")[0]
                s.channels = [ch.split("/")[1] for ch in selected_ai]
                s.ao_channels = [ch.split("/")[1] for ch in selected_ao]
            else:
                raise ValueError(
                    "[PYDAQ] Missing configuration: Please ensure device and channel are properly defined."
                )

            check_ni_inputs(selected_ai, self.terminal_config_combo.currentText())
            s.terminal = s.term_map[self.terminal_config_combo.currentText()]
            s.step_max = self.step_range_max_in.value()
            s.step_min = self.step_range_min_in.value()
            s.ts = self.Ts_in.value()
            s.session_duration = self.sesh_dur_in.value()
            s.step_time = self.step_on_s_in.value()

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
                low, high = sorted((s.step_min, s.step_max))
                if raw.min() < low or raw.max() > high:
                    raise ValueError(f"Data out of range [{low:g}, {high:g}] V")
                s.input_signal = raw
            elif source_kind != "step":
                low, high = sorted((s.step_min, s.step_max))
                if low >= high:
                    low, high = 0.0, 5.0
                samples, _ = generate_source_waveform(
                    source_kind,
                    s.ts,
                    s.session_duration,
                    (low, high),
                    params=self.signal_source_settings.get(source_kind),
                    arduino=False,
                )
                s.input_signal = samples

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
            s.open_loop_experiment_nidaq()
            self.signals.returned.emit(s)

        except Exception as e:
            # Standardized GUI Error Window
            err_msg = str(e)
            if err_msg:
                warnings.warn(err_msg, stacklevel=2)

            error_w = Error_window()

            # Dynamic GUI Message routing
            if "Dimension mismatch" in err_msg:
                error_w.ui.confirm.setText(
                    "Dimension mismatch: Number of selected channels incorrect."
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
                s.error_path = True
            return  # Exit function to prevent execution

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def _nidaq_info(self):
        populate_nidaq_info(self, NIDAQ_AVAILABLE, nidaqmx)

    def update_channels(self):
        refresh_nidaq_dual_channels(self, NIDAQ_AVAILABLE, nidaqmx)
        offer_ni_inputs(self)

    def reload_devices_handler(self):
        reload_nidaq_devices(self)

    def pidshow(self):
        self.enabled = True if self.pid_radio_group.checkedId() == -2 else False
        if self.enabled is False:  # Simulate = False
            self.PID_comboBox.setEnabled(False)
        else:
            self.PID_comboBox.setEnabled(True)

    def get_sintony_type(self):
        if self.PID_comboBox.isEnabled():
            self.sintony_type = self.PID_comboBox.currentIndex()  # Can be 0, 1 or 2
        else:
            self.sintony_type = None  # None if desabled

    def _setup_ao_selector(self):
        setup_channel_selector(
            self,
            self.ao_channel_combo,
            self.available_ao_channels,
            self._show_ao_menu,
            self._update_ao_text,
            "ao_menu",
            "ao_actions",
        )

    def _show_ao_menu(self):
        show_channel_menu(self.ao_menu, self.ao_channel_combo)

    def _update_ao_text(self):
        update_channel_selector_text(self.ao_channel_combo, self.ao_actions, self.get_selected_ao())

    def get_selected_ao(self):
        selected = [a.text() for a in self.ao_actions if a.isChecked()]
        return (
            selected
            if selected
            else (self.available_ao_channels[:1] if self.available_ao_channels else [])
        )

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
        return (
            selected
            if selected
            else (self.available_ai_channels[:1] if self.available_ai_channels else [])
        )
