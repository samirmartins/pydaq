import numpy as np
from PySide6.QtWidgets import QWidget

from pydaq.utils.base import get_default_desktop_path

from ..guis.lqr_matrices_widget import Select_LQR_Matrices_Widget
from ..guis.lqr_reference_widget import Select_LQR_Reference_Widget
from ..lqr_control import LQRControl
from ..uis.ui_PyDAQ_lqr_control_Arduino_widget import Ui_Arduino_LQR_Control
from .error_window_gui import Error_window
from .gui_helpers import (
    ARDUINO_ANALOG_INPUTS,
    ARDUINO_DEFAULT_PWM_PIN,
    ARDUINO_PWM_PINS,
    GuiSignals,
    apply_lqr_matrices,
    apply_lqr_reference_values,
    auto_update_lqr_duration,
    locate_directory,
    open_lqr_matrices_window,
    setup_channel_selector,
    show_channel_menu,
    show_error,
    update_channel_selector_text,
    update_com_ports_combo,
    update_lqr_plot_options,
    with_details,
)


class LQRControl_Arduino_Widget(QWidget, Ui_Arduino_LQR_Control):
    def __init__(self, *args):
        super(LQRControl_Arduino_Widget, self).__init__()
        self.setupUi(self)

        # Connecting Signals
        self.reload_devices.released.connect(self.update_com_ports)
        self.path_folder_browse.released.connect(self.locate_path)
        self.start_lqr_control.released.connect(self.start_func_LQR_Control)
        self.label_warning.hide()
        self.plot_radio_group.buttonToggled.connect(self._update_warning_label)
        self.insert_matrices.released.connect(self.openMatricesWindow)
        self.simulate_radio_group.buttonToggled.connect(self.on_simulate_change)
        self.plot_radio_group.buttonToggled.connect(self._update_plot_options)
        self._update_plot_options()
        self.on_simulate_change()
        self.signals = GuiSignals()

        # Setting the starting values for some widgets
        self.update_com_ports()
        self.path_line_edit.setText(get_default_desktop_path())

        # Available channels (Arduino logic)
        self.available_ai_channels = list(ARDUINO_ANALOG_INPUTS)
        self.available_ao_channels = list(ARDUINO_PWM_PINS)

        self._setup_ai_selector()
        self._setup_ao_selector()

        # LQR matrices
        self.A = None
        self.B = None
        self.C = None
        self.D = None
        self.Q = None
        self.R = None

        # Tracking LQR references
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

    def openMatricesWindow(self):
        open_lqr_matrices_window(
            self,
            Select_LQR_Matrices_Widget,
            True if self.simulate_radio_group.checkedId() == -2 else False,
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

    # --- NEW: Auto calculate session duration based on file ---
    def auto_update_duration(self):
        auto_update_lqr_duration(self)

    def start_func_LQR_Control(self):
        try:
            simulate = True if self.simulate_radio_group.checkedId() == -2 else False
            output_mode = "arduino_pwm" if self.Arduino_PWM_radio.isChecked() else "free"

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

            # --- NEW: Validation for Trajectory Duration ---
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
            else:
                l.plot_mode = "no"

            if simulate:
                l.output_mode = output_mode
                l.simulate_lqr()
                return

            l.channels = self.get_selected_ai()
            l.ao_channels = self.get_selected_ao()

            A_arr = np.array(self.A)
            B_arr = np.array(self.B)

            n_states = len(l.channels)
            n_inputs = len(l.ao_channels)

            # Check matrix A: must be square and match the number of AI channels
            if A_arr.ndim != 2 or A_arr.shape[0] != A_arr.shape[1] or A_arr.shape[0] != n_states:
                raise ValueError(
                    f"[PYDAQ] Dimension mismatch: Matrix A must be {n_states}x{n_states} to match AI channels!"
                )

            # Check matrix B: rows must match AI channels, cols must match AO channels
            if B_arr.ndim != 2 or B_arr.shape[0] != n_states or B_arr.shape[1] != n_inputs:
                raise ValueError(
                    f"[PYDAQ] Dimension mismatch: Matrix B must be {n_states}x{n_inputs} to match AI and AO channels!"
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

            # 4. Config Validation: COM Port
            l.com_port = self.device_combo.currentData()
            if not l.com_port:
                raise ValueError("[PYDAQ] Missing configuration: No valid COM port selected.")

            # 5. GUI-Level Firmware Verification
            try:
                l._open_serial()
                firmware_ok = l._verify_timed_firmware()
                if not firmware_ok:
                    l._close_serial()
            except Exception:
                firmware_ok = False
                l._close_serial()

            if not firmware_ok:
                raise ValueError(
                    "[PYDAQ] PyDAQ Firmware not detected on this board! Open Tools > Hardware Setup to upload the firmware."
                )

            try:
                l.lqr_control_arduino()
            finally:
                l._close_serial()

            if getattr(l, "acquisition_error", None) is not None:
                show_error(with_details("LQR control failed.", l.acquisition_error))
                return
            self.signals.returned.emit(l)

        except Exception as e:
            if "l" in locals():
                l._close_serial()
            import warnings

            err_msg = str(e)
            if err_msg:
                warnings.warn(err_msg)

            error_w = Error_window()

            if "Dimension mismatch" in err_msg:
                error_w.ui.confirm.setText(
                    "Dimension mismatch: Number of selected channels incorrect."
                )
            elif "Firmware" in err_msg:
                error_w.ui.confirm.setText(
                    "Firmware not detected or outdated. Open Tools > Hardware Setup to upload the firmware."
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
            default=ARDUINO_DEFAULT_PWM_PIN,
            scrollable=True,
        )

    def _show_ao_menu(self):
        show_channel_menu(self.ao_menu, self.ao_channel_combo)

    def _update_ao_text(self):
        update_channel_selector_text(self.ao_channel_combo, self.ao_actions, self.get_selected_ao())

    def get_selected_ao(self):
        selected = [a.text() for a in self.ao_actions if a.isChecked()]
        return selected if selected else [self.available_ao_channels[0]]

    def update_values(self, data):
        apply_lqr_matrices(self, data)

    def on_simulate_change(self):
        self.simulate = True if self.simulate_radio_group.checkedId() == -2 else False
        if self.simulate is False:
            self.widget_device.show()
            self.label_device.show()
            self.ai_channel_combo.show()
            self.ao_channel_combo.show()
            self.label_ai_channel.show()
            self.label_ao_channel.show()
            self.widget_ai_channel.show()
            self.widget_ao_channel.show()
            self.label_output.hide()
            self.widget_output.hide()
            self.widget_plot.show()
            self.label_plot.show()

        elif self.simulate is True:
            self.widget_device.hide()
            self.label_device.hide()
            self.ai_channel_combo.hide()
            self.ao_channel_combo.hide()
            self.label_ai_channel.hide()
            self.label_ao_channel.hide()
            self.widget_ai_channel.hide()
            self.widget_ao_channel.hide()
            self.label_output.show()
            self.widget_output.show()
            self.widget_plot.hide()
            self.label_plot.hide()
        self._update_plot_options()

    def on_reference_change(self, checked):  # Adicione o argumento 'checked'
        """
        Triggered when the user toggles the Reference Tracking Radio Group.
        """
        if checked:
            # Safety check: ensure A and B are defined so we know the dimensions
            if self.A is None or self.B is None:
                self.no_reference_radio.blockSignals(True)
                self.no_reference_radio.setChecked(True)
                self.no_reference_radio.blockSignals(False)

                show_error("Please define the LQR Matrices (A, B) first before setting references.")
                return

            self.openReferenceWindow()

    def openReferenceWindow(self):
        self.RefWindow = Select_LQR_Reference_Widget(n_states=self.n_states, n_inputs=self.n_inputs)

        if self.X_ref is not None and self.U_eq is not None:
            current_data = {"X": self.X_ref, "U": self.U_eq}
            for key, value in current_data.items():
                if value is not None:
                    self.RefWindow.default_matrices[key] = value

            self.RefWindow.update_sizes()

        self.RefWindow.dataEntered.connect(self.update_reference_values)
        self.RefWindow.show()

    def update_reference_values(self, data):
        apply_lqr_reference_values(self, data)

    def _update_plot_options(self):
        update_lqr_plot_options(self)
