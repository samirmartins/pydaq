import warnings

import numpy as np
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
    with_details,
)


class LQRControl_NIDAQ_Widget(QWidget, Ui_NIDAQ_LQR_Control):
    def __init__(self, *args):
        super().__init__()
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
        if self.yes_rt_plot_radio.isChecked():
            self.label_warning.show()
        else:
            self.label_warning.hide()

    # --- NEW: Auto calculate session duration based on file ---
    def auto_update_duration(self):
        auto_update_lqr_duration(self)

    def start_func_LQR_Control(self):
        self.simulate = True if self.simulate_radio_group.checkedId() == -2 else False

        # Safety lock: prevents dialog from opening if NI-DAQmx drivers are not found
        if not self.simulate and not is_nidaq_available():
            warnings.warn(
                "[PYDAQ] NI-DAQmx drivers not found! Cannot start hardware control.", stacklevel=2
            )
            show_error("NI-DAQmx drivers not found! Please install NI-MAX.")
            return

        try:
            simulate = True if self.simulate_radio_group.checkedId() == -2 else False

            l = LQRControl()

            # 1. Config Validation: Matrices Defined
            if self.A is None or self.B is None or self.Q is None or self.R is None:
                raise ValueError(
                    "[PYDAQ] Missing configuration: Matrices are not defined. Cannot simulate or run control."
                )

            # 2. Config Validation: Path
            if self.yes_save_radio.isChecked() and self.path_line_edit.text() == "":
                raise ValueError("[PYDAQ] Missing configuration: Empty save path.")
            l.path = self.path_line_edit.text()

            # Common LQR parameters for both Simulation and Hardware
            l.A, l.B, l.C, l.D = self.A, self.B, self.C, self.D
            l.Q, l.R = self.Q, self.R

            l.plot_prefs = {
                "y": self.chk_plot_y.isChecked(),
                "x": self.chk_plot_x.isChecked(),
                "e": self.chk_plot_e.isChecked(),
                "u": self.chk_plot_u.isChecked(),
            }

            if self.yes_rt_plot_radio.isChecked() or self.yes_ate_plot_radio.isChecked():
                if not any(l.plot_prefs.values()):
                    raise ValueError(
                        "[PYDAQ] Missing configuration: Please select at least one axis (y, x, e, or u) to plot."
                    )

            # --- Pass Reference Tracking variables & Duration Validation ---
            if self.yes_reference_radio.isChecked():
                if self.X_ref is None or self.U_eq is None:
                    raise ValueError(
                        "[PYDAQ] Missing configuration: Reference Tracking is enabled but X_ref or U_eq are empty."
                    )

                # Check if the user maliciously/accidentally altered the duration
                if self.is_trajectory:
                    expected_duration = self.trajectory_steps * self.Ts_in.value()
                    # Using a small tolerance (1e-3) due to float approximations
                    if abs(self.sesh_dur_in.value() - expected_duration) > 1e-3:
                        raise ValueError(
                            f"[PYDAQ] Trajectory File Mismatch: Session duration must be exactly {expected_duration:.2f}s "
                            f"({self.trajectory_steps} rows * {self.Ts_in.value()}s) to match the uploaded trajectory file."
                        )

                l.use_reference = True
                l.x_ref = self.X_ref
                l.u_eq = self.U_eq
            else:
                l.use_reference = False

            l.ts = self.Ts_in.value()
            l.session_duration = self.sesh_dur_in.value()
            l.save = True if self.save_radio_group.checkedId() == -2 else False

            if self.yes_rt_plot_radio.isChecked():
                l.plot_mode = "realtime"
            elif self.yes_ate_plot_radio.isChecked():
                l.plot_mode = "end"
            else:  # self.No_radio.isChecked()
                l.plot_mode = "no"

            A_arr = np.array(self.A)
            B_arr = np.array(self.B)

            # Determine number of states and inputs based on mode
            if simulate:
                n_states = self.n_states
                n_inputs = self.n_inputs
            else:
                # Input and output range for hardware
                selected_ao = self.get_selected_ao()
                selected_ai = self.get_selected_ai()

                if not selected_ai or not selected_ao:
                    raise ValueError(
                        "[PYDAQ] Missing configuration: No AI or AO channels selected for hardware control."
                    )

                l.device = selected_ao[0].split("/")[0]
                l.channels = [ch.split("/")[1] for ch in selected_ai]
                l.ao_channels = [ch.split("/")[1] for ch in selected_ao]

                n_states = len(l.channels)  # Number of AI channels
                n_inputs = len(l.ao_channels)  # Number of AO channels

            # Check matrix A: must be square and match the number of states
            if A_arr.ndim != 2 or A_arr.shape[0] != A_arr.shape[1] or A_arr.shape[0] != n_states:
                raise ValueError(
                    f"[PYDAQ] Dimension mismatch: Matrix A must be {n_states}x{n_states} to match system states!"
                )

            # Check matrix B: rows must match states, cols must match inputs
            if B_arr.ndim != 2 or B_arr.shape[0] != n_states or B_arr.shape[1] != n_inputs:
                raise ValueError(
                    f"[PYDAQ] Dimension mismatch: Matrix B must be {n_states}x{n_inputs} to match system inputs!"
                )

            if self.yes_reference_radio.isChecked():
                X_arr = np.array(self.X_ref, ndmin=2)
                U_arr = np.array(self.U_eq, ndmin=2)

                if X_arr.shape[1] != n_states:
                    raise ValueError(
                        f"[PYDAQ] Dimension mismatch: Reference X_ref must have {n_states} columns (states) to match Matrix A / AI channels!"
                    )

                if U_arr.shape[1] != n_inputs:
                    raise ValueError(
                        f"[PYDAQ] Dimension mismatch: Reference U_eq must have {n_inputs} columns (inputs) to match Matrix B / AO channels!"
                    )

            # --- SIMULATION MODE ---
            if simulate:
                l.simulate_lqr()
                return  # IMPORTANT: stop here

            # --- HARDWARE MODE ---
            check_ni_inputs(selected_ai, self.terminal_config_combo.currentText())
            l.terminal = l.term_map[self.terminal_config_combo.currentText()]

            l.lqr_control_nidaq()
            self.signals.returned.emit(l)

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
            elif "Matrices are not defined" in err_msg:
                error_w.ui.confirm.setText(
                    "Missing configuration: LQR Matrices (A, B, Q, R) must be defined before running."
                )
            elif "Trajectory File Mismatch" in err_msg:
                error_w.ui.confirm.setText(
                    "Trajectory File Mismatch: Session duration must match the uploaded trajectory file."
                )
            else:
                error_w.ui.confirm.setText(
                    with_details(
                        "Missing configuration: Please ensure device, channels, and save path are properly defined.",
                        e,
                    )
                )

            error_w.exec()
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
        self.simulate = True if self.simulate_radio_group.checkedId() == -2 else False
        if self.simulate is False:  # Simulate = False
            self.widget_device.show()
            self.label_device.show()
            self.ai_channel_combo.show()
            self.ao_channel_combo.show()
            self.label_ai_channel.show()
            self.label_ao_channel.show()
            self.widget_ai_channel.show()
            self.widget_ao_channel.show()
            self.label_terminal.show()
            self.widget_terminal.show()
            self.widget_plot.show()
            self.label_plot.show()
        elif self.simulate is True:  # Simulate = True
            self.widget_device.hide()
            self.label_device.hide()
            self.ai_channel_combo.hide()
            self.ao_channel_combo.hide()
            self.label_ai_channel.hide()
            self.label_ao_channel.hide()
            self.widget_ai_channel.hide()
            self.widget_ao_channel.hide()
            self.label_terminal.hide()
            self.widget_terminal.hide()
            self.widget_plot.hide()
            self.label_plot.hide()
        self._update_plot_options()

    def on_reference_change(self, checked):  # Adicione 'checked'
        if checked:
            if self.A is None or self.B is None:
                self.no_reference_radio.blockSignals(True)
                self.no_reference_radio.setChecked(True)
                self.no_reference_radio.blockSignals(False)

                show_error("Please define the LQR Matrices (A, B) first before setting references.")
                return

            self.openReferenceWindow()

    def openReferenceWindow(self):
        """
        Opens the widget to input X_ref and U_eq matrices.
        Passes the current n_states and n_inputs to lock the table dimensions.
        """
        self.RefWindow = Select_LQR_Reference_Widget(n_states=self.n_states, n_inputs=self.n_inputs)

        # Reopen with the values already entered, as the matrix editor does
        if self.X_ref is not None and self.U_eq is not None:
            # Create a dictionary with current data to update the table defaults
            current_data = {"X": self.X_ref, "U": self.U_eq}

            # Update the defaults in the matrix widget before showing it
            for key, value in current_data.items():
                if value is not None:
                    self.RefWindow.default_matrices[key] = value

            # Refresh tables with "cached" values
            self.RefWindow.update_sizes()

        self.RefWindow.dataEntered.connect(self.update_reference_values)
        self.RefWindow.show()

    def update_reference_values(self, data):
        apply_lqr_reference_values(self, data)

    def _update_plot_options(self):
        update_lqr_plot_options(self)
