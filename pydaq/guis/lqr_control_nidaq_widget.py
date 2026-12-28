import warnings

from PySide6.QtWidgets import QWidget

from pydaq.utils.base import NIDAQ_AVAILABLE, get_default_desktop_path, is_nidaq_available, nidaqmx

from ..guis.lqr_matrices_widget import Select_LQR_Matrices_Widget
from ..guis.lqr_reference_widget import Select_LQR_Reference_Widget
from ..lqr_control import LQRControl
from ..uis.ui_PyDAQ_lqr_control_NIDAQ_widget import Ui_NIDAQ_LQR_Control
from .error_window_gui import Error_window
from .gui_helpers import (
    GuiSignals,
    apply_lqr_matrices,
    apply_lqr_reference_values,
    auto_update_lqr_duration,
    check_ni_inputs,
    locate_directory,
    offer_ni_inputs,
    open_lqr_matrices_window,
    populate_nidaq_info,
    refresh_nidaq_dual_channels,
    reload_nidaq_devices,
    selected_ni_inputs,
    setup_channel_selector,
    show_channel_menu,
    show_error,
    update_channel_selector_text,
    update_lqr_plot_options,
)
from .lqr_widget_helpers import (
    build_lqr_controller,
    handle_lqr_reference_toggle,
    handle_lqr_start_error,
    open_lqr_reference_window,
    validate_lqr_dimensions,
)


class LQRControl_NIDAQ_Widget(QWidget, Ui_NIDAQ_LQR_Control):
    def __init__(self, *args, skip_device_scan=False):
        super().__init__()
        self.setupUi(self)
        # Gathering nidaq info
        if skip_device_scan:
            self.device_names, self.device_type = [], []
        else:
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

        # Connecting Signals
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_lqr_control.released.connect(self.start_func_LQR_Control)
        self.device_combo.currentIndexChanged.connect(self.update_channels)
        self.label_warning.hide()
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)
        self.reload_devices.released.connect(self.reload_devices_handler)
        self.insert_matrices.released.connect(self.openMatricesWindow)
        self.simulate_radio_group.buttonToggled.connect(self.on_simulate_change)
        self.plot_radio_group.buttonToggled.connect(self._update_plot_options)
        self._update_plot_options()
        self.on_simulate_change()
        self.signals = GuiSignals()

        # LQR matrices
        self.A = None
        self.B = None
        self.C = None
        self.D = None
        self.Q = None
        self.R = None

        # --- NEW: Tracking LQR references ---
        self.X_ref = None
        self.U_eq = None
        self.n_states = 2  # Default fallback
        self.n_inputs = 2  # Default fallback

        # --- NEW: Trajectory logic variables ---
        self.is_trajectory = False
        self.trajectory_steps = 1

        self.yes_reference_radio.toggled.connect(self.on_reference_change)

        # --- NEW: Auto update duration when Sample Period (Ts) changes ---
        if hasattr(self, "Ts_in"):
            self.Ts_in.valueChanged.connect(self.auto_update_duration)

    def _update_warning_label(self):
        self.label_warning.setVisible(self.yes_rt_plot_radio.isChecked())

    def auto_update_duration(self):
        auto_update_lqr_duration(self)

    def start_func_LQR_Control(self):
        self.simulate = self.simulate_radio_group.checkedId() == -2

        # Safety lock: prevents dialog from opening if NI-DAQmx drivers are not found
        if not self.simulate and not is_nidaq_available():
            warnings.warn(
                "[PYDAQ] NI-DAQmx drivers not found! Cannot start hardware control.", stacklevel=2
            )
            show_error("NI-DAQmx drivers not found! Please install NI-MAX.")
            return

        try:
            simulate = self.simulate_radio_group.checkedId() == -2
            l = build_lqr_controller(self, LQRControl)

            if simulate:
                n_states = self.n_states
                n_inputs = self.n_inputs
            else:
                selected_ao = self.get_selected_ao()
                selected_ai = self.get_selected_ai()

                if not selected_ai or not selected_ao:
                    raise ValueError(
                        "[PYDAQ] Missing configuration: No AI or AO channels selected for hardware control."
                    )

                l.device = selected_ao[0].split("/")[0]
                l.channels = [ch.split("/")[1] for ch in selected_ai]
                l.ao_channels = [ch.split("/")[1] for ch in selected_ao]

                n_states = len(l.channels)
                n_inputs = len(l.ao_channels)

            validate_lqr_dimensions(self, n_states, n_inputs, hardware_labels=False)

            if simulate:
                l.simulate_lqr()
                return

            check_ni_inputs(selected_ai, self.terminal_config_combo.currentText())
            l.terminal = l.term_map[self.terminal_config_combo.currentText()]

            l.lqr_control_nidaq()
            self.signals.returned.emit(l)

        except Exception as e:
            handle_lqr_start_error(e, Error_window, include_firmware=False)
            return

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def _nidaq_info(self):
        populate_nidaq_info(self, NIDAQ_AVAILABLE, nidaqmx)

    def update_channels(self):
        refresh_nidaq_dual_channels(self, NIDAQ_AVAILABLE, nidaqmx)
        offer_ni_inputs(self)

    def reload_devices_handler(self):
        reload_nidaq_devices(self)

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

    def update_values(self, data):
        apply_lqr_matrices(self, data)

    def openMatricesWindow(self):
        open_lqr_matrices_window(
            self, Select_LQR_Matrices_Widget, self.yes_simulate_radio.isChecked()
        )

    def on_simulate_change(self):
        self.simulate = self.simulate_radio_group.checkedId() == -2
        show_hw = not self.simulate
        for widget in (
            self.widget_device,
            self.label_device,
            self.ai_channel_combo,
            self.ao_channel_combo,
            self.label_ai_channel,
            self.label_ao_channel,
            self.widget_ai_channel,
            self.widget_ao_channel,
            self.label_terminal,
            self.widget_terminal,
            self.widget_plot,
            self.label_plot,
        ):
            widget.setVisible(show_hw)
        self._update_plot_options()

    def on_reference_change(self, checked):
        handle_lqr_reference_toggle(self, checked)

    def openReferenceWindow(self):
        open_lqr_reference_window(self, Select_LQR_Reference_Widget)

    def update_reference_values(self, data):
        apply_lqr_reference_values(self, data)

    def _update_plot_options(self):
        update_lqr_plot_options(self)
