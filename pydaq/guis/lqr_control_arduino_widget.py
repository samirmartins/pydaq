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
from .lqr_widget_helpers import (
    build_lqr_controller,
    handle_lqr_reference_toggle,
    handle_lqr_start_error,
    open_lqr_reference_window,
    validate_lqr_dimensions,
)


class LQRControl_Arduino_Widget(QWidget, Ui_Arduino_LQR_Control):
    def __init__(self, *args):
        super().__init__()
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

        self.is_trajectory = False
        self.trajectory_steps = 1

        self.yes_reference_radio.toggled.connect(self.on_reference_change)

        if hasattr(self, "Ts_in"):
            self.Ts_in.valueChanged.connect(self.auto_update_duration)

    def openMatricesWindow(self):
        open_lqr_matrices_window(
            self,
            Select_LQR_Matrices_Widget,
            self.simulate_radio_group.checkedId() == -2,
        )

    def _update_warning_label(self):
        self.label_warning.setVisible(self.yes_rt_plot_radio.isChecked())

    def update_com_ports(self):
        update_com_ports_combo(self.device_combo)

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def auto_update_duration(self):
        auto_update_lqr_duration(self)

    def start_func_LQR_Control(self):
        l = None
        try:
            simulate = self.simulate_radio_group.checkedId() == -2
            output_mode = "arduino_pwm" if self.Arduino_PWM_radio.isChecked() else "free"
            l = build_lqr_controller(self, LQRControl)

            if simulate:
                l.output_mode = output_mode
                l.simulate_lqr()
                return

            l.channels = self.get_selected_ai()
            l.ao_channels = self.get_selected_ao()
            validate_lqr_dimensions(self, len(l.channels), len(l.ao_channels), hardware_labels=True)

            l.com_port = self.device_combo.currentData()
            if not l.com_port:
                raise ValueError("[PYDAQ] Missing configuration: No valid COM port selected.")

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
            if l is not None:
                l._close_serial()
            handle_lqr_start_error(e, Error_window, include_firmware=True)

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
            self.widget_plot,
            self.label_plot,
        ):
            widget.setVisible(show_hw)
        self.label_output.setVisible(self.simulate)
        self.widget_output.setVisible(self.simulate)
        self._update_plot_options()

    def on_reference_change(self, checked):
        """Triggered when the user toggles the Reference Tracking Radio Group."""
        handle_lqr_reference_toggle(self, checked)

    def openReferenceWindow(self):
        open_lqr_reference_window(self, Select_LQR_Reference_Widget)

    def update_reference_values(self, data):
        apply_lqr_reference_values(self, data)

    def _update_plot_options(self):
        update_lqr_plot_options(self)
