import ast
import warnings
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QFileDialog, QWidget

from pydaq.utils.base import get_default_desktop_path

from ..data_driven_control import DataDrivenControl
from ..guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog
from ..uis.ui_PyDAQ_data_driven_control_Arduino_widget import Ui_Arduino_Data_Driven_Control
from .ddc_matrix_inputs import install_matrix_inputs
from .gui_helpers import (
    ARDUINO_ANALOG_INPUTS,
    ARDUINO_DEFAULT_PWM_PIN,
    ARDUINO_PWM_PINS,
    GuiSignals,
    bind_ddc_simulation_defaults,
    configure_ddc_simulation_cycle,
    list_serial_ports,
    locate_directory,
    port_label,
    show_error,
)


def _recording_columns(path):
    first_columns = {
        "prbs.dat": ("time_s",),
        "excitation.dat": ("time_s",),
        "measurement.dat": ("time_s", "setpoint_v"),
        "control_action.dat": ("applied_voltage_v", "pwm_count"),
    }.get(path.name.lower())
    if first_columns and path.is_file():
        with path.open(encoding="utf-8") as stream:
            header = stream.readline().split()
        if len(header) > 1 and header[0] == "#" and header[1] in first_columns:
            return header[1:]
    return []


def load_vector_file(path, field_name):
    """Load an NCbT vector from a legacy file or a named column in a DDC recording."""
    path = path.strip()
    if not path:
        raise ValueError(f"[PYDAQ] File path for {field_name} cannot be empty.")
    file_path = Path(path)
    if file_path.suffix.lower() != ".dat":
        raise ValueError(
            f"[PYDAQ] Invalid file for {field_name}. Only PyDAQ .dat files are supported."
        )
    if not file_path.is_file():
        raise ValueError(f"[PYDAQ] File not found for {field_name}: {path}")
    columns = _recording_columns(file_path)
    if columns:
        name = {"u": "applied_voltage_v", "y": "measurement_v", "r": "setpoint_v", "t": "time_s"}[
            field_name
        ]
        if field_name == "u" and name not in columns and "pwm_count" in columns:
            data = np.loadtxt(file_path, usecols=columns.index("pwm_count")) * 5.0 / 255
        elif name not in columns:
            raise ValueError(f"[PYDAQ] {file_path.name} does not contain the {name} column.")
        else:
            data = np.loadtxt(file_path, usecols=columns.index(name))
    else:
        try:
            data = np.loadtxt(file_path, delimiter=",")
        except ValueError:
            data = np.loadtxt(file_path)
    data = np.asarray(data, dtype=float).flatten()
    if data.size == 0:
        raise ValueError(f"[PYDAQ] The {field_name} .dat file is empty.")
    if not np.all(np.isfinite(data)):
        raise ValueError(f"[PYDAQ] The {field_name} .dat file contains invalid values.")
    return data


def estimate_rho_from_files(
    u_path,
    y_path,
    r_path,
    t_path,
    *,
    beta,
    num_M,
    den_M,
    period,
    l,
    numerator,
    denominator,
    setpoint,
    unit,
):
    """Run NCbT on recorded u and y (closed loop when r is given) and describe the estimate."""
    combined_excitation = False
    if u_path and (not y_path or u_path == y_path):
        source = Path(u_path.strip())
        if source.name.lower() in ("prbs.dat", "excitation.dat") and _recording_columns(source):
            y_path = u_path
            t_path = t_path or u_path
            combined_excitation = source.name.lower() == "excitation.dat"
    # u and y are required
    if not u_path or not y_path:
        raise ValueError("Missing u or y data files. Both are required for NCbT.")

    # Report which file failed to load
    try:
        u = load_vector_file(u_path, "u")
    except Exception as e:
        raise ValueError(f"Failed to load u file '{u_path}': {e}") from e

    try:
        y = load_vector_file(y_path, "y")
    except Exception as e:
        raise ValueError(f"Failed to load y file '{y_path}': {e}") from e

    # t is optional
    if t_path:
        try:
            t = load_vector_file(t_path, "t")
        except Exception as e:
            raise ValueError(f"Failed to load t file '{t_path}': {e}") from e
    else:
        t = None

    # Controller without rho; NCbT estimates it below
    ddc = DataDrivenControl(
        rho=None,
        beta=beta,
        setpoint=setpoint,
        numerator=numerator,
        denominator=denominator,
        calibration_equation_vu="1*x",
        calibration_equation_uv="1*x",
        unit=unit,
        period=period,
    )

    # Closed loop when r is given
    if r_path:
        try:
            r = load_vector_file(r_path, "r")
        except Exception as e:
            raise ValueError(f"Failed to load r file '{r_path}': {e}") from e

        # Every vector must have the same length
        if len(u) != len(y) or len(u) != len(r) or (t is not None and len(u) != len(t)):
            raise ValueError("u, y, r and t (if provided) must have the same length.")

        rho = ddc.tune_ncbt_closed_loop(
            u=u, y=y, r=r, num_M=num_M, den_M=den_M, Ts=period, t=t, l=l, beta=beta
        )
        mode_text = "NCbT mode: Closed-loop"
        call_text = f"NCbT_closed(u, y, r, num_M, den_M, Ts={period}, l={l})"
    else:
        # Open loop: no r
        if t is not None and len(u) != len(t):
            raise ValueError("u, y and t must have the same length.")

        mode_text = "NCbT mode: Open-loop"
        if combined_excitation:
            import json

            from ..utils.excitation import recording_offset, validate_ddc_samples

            info = None
            timing_file = source.parent / "timing.json"
            legacy_metadata = source.with_suffix(".json")
            if timing_file.exists():
                timing_data = json.loads(timing_file.read_text(encoding="utf-8"))
                if isinstance(timing_data, dict) and isinstance(
                    timing_data.get("excitation"), dict
                ):
                    info = timing_data["excitation"]
            if info is None and legacy_metadata.exists():
                info = json.loads(legacy_metadata.read_text(encoding="utf-8"))
            if info is not None:
                if recording_offset(info, len(u), period):
                    u, y, t = u[1:], y[:-1], t[:-1]
            else:
                mode_text += " (no metadata, completeness unverified)"
            validate_ddc_samples(t, u, y, len(u), period, l, len(beta))
        rho = ddc.tune_ncbt_open_loop(
            u=u,
            y=y,
            num_M=num_M,
            den_M=den_M,
            Ts=period,
            t=t,
            l=l,
            beta=beta,
        )
        call_text = f"NCbT_open(u, y, num_M, den_M, Ts={period}, l={l})"

    # Text shown in the rho box
    rho_display = f"{mode_text}\nUsing: {call_text}\n\nEstimated rho:\n"
    for i, val in enumerate(rho):
        rho_display += f"rho[{i}] = {val:.10g}\n"
    return ddc, rho, rho_display


class Data_Driven_Control_Arduino_Widget(QWidget, Ui_Arduino_Data_Driven_Control):
    """
    Arduino widget for PYDAQ Data-Driven Control using NCbT.

    This widget is based on PID_Control_Arduino_Widget, but replaces the PID
    gain configuration by the NCbT configuration.

    In NCbT:
        beta defines the controller structure.
        rho is computed by pyncbt.
        C(q) = sum_i rhoq
    """

    def __init__(self, *args):
        super(Data_Driven_Control_Arduino_Widget, self).__init__()
        self.setupUi(self)
        self.signals = GuiSignals()
        install_matrix_inputs(
            self,
            [
                ("lineEdit_numerator", "vector"),
                ("lineEdit_denominator", "vector"),
                ("plainTextEdit_beta", "beta"),
                ("lineEdit_num_M", "vector"),
                ("lineEdit_den_M", "vector"),
            ],
        )

        # Hide old equation/image preview for now.
        if hasattr(self, "frame_equation"):
            self.frame_equation.hide()

        # r is optional and only used by NCbT_closed.
        if hasattr(self, "lineEdit_r_data_path"):
            self.lineEdit_r_data_path.setPlaceholderText("only for NCbT closed loop")

        # Calling the functions
        self.update_com_ports()
        self.setWindowTitle("PYDAQ - Data-Driven Control Arduino")

        self.reload_devices.clicked.connect(self.update_com_ports)

        # Keep the setpoint unit selector, but remove the optional calibration
        # editor from the DDC interface to match the NI-DAQ workflow.
        # DDC therefore uses identity scaling (engineering value == voltage).
        for name in (
            "label_unit",
            "widget_unit",
            "label_equation",
            "widget_equation",
            "label_i_equation",
        ):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.hide()

        self.equationvu = "1*x"
        self.equationuv = "1*x"

        self.simulate_radio_group.buttonClicked.connect(self.on_simulate_change)
        self.on_simulate_change()

        self.pushButton_confirm.released.connect(self.confirm_parameters)
        self.pushButton_start.clicked.connect(self.show_graph_window)

        self.path_folder_browse.released.connect(self.locate_path)

        # Optional NCbT data browse buttons.
        # These widgets must be created in the new .ui file.
        if hasattr(self, "pushButton_load_u"):
            self.pushButton_load_u.clicked.connect(self.locate_u_file)

        if hasattr(self, "pushButton_load_y"):
            self.pushButton_load_y.clicked.connect(self.locate_y_file)

        if hasattr(self, "pushButton_load_r"):
            self.pushButton_load_r.clicked.connect(self.locate_r_file)

        if hasattr(self, "pushButton_load_t"):
            self.pushButton_load_t.clicked.connect(self.locate_t_file)

        # Setting the starting values for some widgets
        self.path_line_edit.setText(get_default_desktop_path())

        # NCbT parameters
        self.beta = None
        self.rho = None
        self.num_M = None
        self.den_M = None
        self.l = 20

        self.u_data_path = ""
        self.y_data_path = ""
        self.r_data_path = ""
        self.t_data_path = ""

        self._set_default_ncbt_fields()
        self.doubleSpinBox_setpoint.setValue(2.5)
        bind_ddc_simulation_defaults(self)

        # Available channels - Arduino logic
        self.available_ai_channels = list(ARDUINO_ANALOG_INPUTS)
        self.available_ao_channels = list(ARDUINO_PWM_PINS)

        # Updating combo boxes for single channel selection
        self.ai_channel_combo.clear()
        self.ao_channel_combo.clear()
        self.ai_channel_combo.addItems(self.available_ai_channels)
        self.ao_channel_combo.addItems(self.available_ao_channels)
        self.ao_channel_combo.setMaxVisibleItems(8)
        self.ao_channel_combo.setCurrentText(ARDUINO_DEFAULT_PWM_PIN)

    def _set_default_ncbt_fields(self):
        """
        Fill default NCbT fields if they exist in the UI.

        The beta shown here is only a starting example. In practice, beta is
        a user-defined controller structure and must be validated before
        starting the control dialog.
        """

        if hasattr(self, "plainTextEdit_beta"):
            self.plainTextEdit_beta.setPlainText(
                "[\n"
                "    ([1], [1, -1]),\n"
                "    ([0, 1], [1, -1]),\n"
                "    ([0, 0, 1], [1, -1]),\n"
                "    ([0, 0, 0, 1], [1, -1]),\n"
                "    ([0, 0, 0, 0, 1], [1, -1]),\n"
                "    ([0, 0, 0, 0, 0, 1], [1, -1])\n"
                "]"
            )

        if hasattr(self, "lineEdit_num_M"):
            self.lineEdit_num_M.setText("[0, 0.2, 0]")

        if hasattr(self, "lineEdit_den_M"):
            self.lineEdit_den_M.setText("[1, -1.2, 0.4]")

        if hasattr(self, "spinBox_l"):
            self.spinBox_l.setValue(20)

    def update_com_ports(self):
        """Update COM ports and store the real device in itemData."""

        selected_device = self.comboBox_arduino.currentData()
        ports = list_serial_ports()

        self.comboBox_arduino.blockSignals(True)
        self.comboBox_arduino.clear()
        self.com_ports = []

        for port in ports:
            self.comboBox_arduino.addItem(port_label(port), port.device)
            self.com_ports.append(port.device)

        from .gui_helpers import restore_device

        restore_device(self.comboBox_arduino, selected_device)
        self.comboBox_arduino.blockSignals(False)

    def on_simulate_change(self):
        """
        Switch interface between simulation mode and Arduino hardware mode.
        """

        self.simulate = True if self.simulate_radio_group.checkedId() == -2 else False

        if self.simulate is False:
            self.widget_arduino.show()
            self.label_arduino.show()

            self.widget_polynomial.hide()
            self.label_system_equation.hide()
            self.label_i_polinomial.hide()

            self.ai_channel_combo.show()
            self.ao_channel_combo.show()
            self.label_ai_channel.show()
            self.label_ao_channel.show()
            self.widget_ai_channel.show()
            self.widget_ao_channel.show()

        elif self.simulate is True:
            self.widget_arduino.hide()
            self.label_arduino.hide()

            self.widget_polynomial.show()
            self.label_system_equation.show()
            self.label_i_polinomial.show()

            self.ai_channel_combo.hide()
            self.ao_channel_combo.hide()
            self.label_ai_channel.hide()
            self.label_ao_channel.hide()
            self.widget_ai_channel.hide()
            self.widget_ao_channel.hide()

    def confirm_parameters(self):
        """
        Load the recorded files, tune rho with NCbT (open or closed loop) and show it.
        """
        try:
            self.beta = self.read_beta_from_ui()
            self.num_M = self.read_num_M_from_ui()
            self.den_M = self.read_den_M_from_ui()
            self.l = self.read_l_from_ui()

            self.numerator = self.lineEdit_numerator.text().strip()
            self.denominator = self.lineEdit_denominator.text().strip()
            self.setpoint = self.doubleSpinBox_setpoint.value()
            self.period = self.doubleSpinBox_period.value()
            self.equationvu = "1*x"
            self.equationuv = "1*x"
            self.getunit()

            u_path = self.lineEdit_u_data_path.text().strip()
            y_path = self.lineEdit_y_data_path.text().strip()
            r_path = (
                self.lineEdit_r_data_path.text().strip()
                if hasattr(self, "lineEdit_r_data_path")
                else ""
            )
            t_path = (
                self.lineEdit_t_data_path.text().strip()
                if hasattr(self, "lineEdit_t_data_path")
                else ""
            )

            ddc, rho, rho_display = estimate_rho_from_files(
                u_path,
                y_path,
                r_path,
                t_path,
                beta=self.beta,
                num_M=self.num_M,
                den_M=self.den_M,
                period=self.period,
                l=self.l,
                numerator=self.numerator,
                denominator=self.denominator,
                setpoint=self.setpoint,
                unit=self.unit,
            )
            self.ddc = ddc
            self.rho = rho

            self.plainTextEdit_rho.setPlainText(rho_display)

            print("[PYDAQ] Controller estimated successfully.")

        except Exception as e:
            err_msg = f"[PYDAQ] Error estimating data-driven controller:\n{str(e)}"
            warnings.warn(err_msg)
            show_error(err_msg)

    def show_graph_window(self):
        """
        Open the control window. If rho has not been estimated, the window collects data and tunes it first.
        """
        try:
            if self.yes_save_radio.isChecked() and self.path_line_edit.text() == "":
                raise ValueError("Missing configuration: Empty save path.")
            self.path = self.path_line_edit.text()

            self.setpoint = self.doubleSpinBox_setpoint.value()
            self.getunit()
            self.equationvu = "1*x"
            self.equationuv = "1*x"
            self.period = self.doubleSpinBox_period.value()
            self.numerator = self.lineEdit_numerator.text()
            self.denominator = self.lineEdit_denominator.text()
            self.save = self.yes_save_radio.isChecked()
            self.simulate = self.yes_simulate_radio.isChecked()

            self.beta = self.read_beta_from_ui()
            self.num_M = self.read_num_M_from_ui()
            self.den_M = self.read_den_M_from_ui()
            self.l = self.read_l_from_ui()

            if self.simulate:
                self.channels = [" "]
                self.ao_channels = [" "]
                self.com_port = None
            else:
                self.channels = [self.ai_channel_combo.currentText()]
                self.ao_channels = [self.ao_channel_combo.currentText()]
                if not self.channels[0] or not self.ao_channels[0]:
                    raise ValueError("Invalid channels.")
                self.com_port = self.comboBox_arduino.currentData()
                if not self.com_port:
                    raise ValueError(
                        "No valid serial port is selected. Connect the Arduino "
                        "and click the reload button."
                    )

            self.board = "arduino"

            plot_window = Data_Driven_Control_Window_Dialog(self)
            plot_window.prbs_host = self.comboBox_arduino.window()
            plot_window.check_board(
                self.board, self.com_port, self.ao_channels, self.channels, None, self.simulate
            )

            plot_window.set_parameters(
                rho=None,  # collect data and tune before control
                beta=self.beta,
                numerator=self.numerator,
                denominator=self.denominator,
                setpoint=self.setpoint,
                unit=self.unit,
                equationvu=self.equationvu,
                equationuv=self.equationuv,
                period=self.period,
                path=self.path,
                save=self.save,
                u_data_path=None,
                y_data_path=None,
                r_data_path=None,
                t_data_path=None,
                num_M=self.num_M,
                den_M=self.den_M,
                l=self.l,
            )
            plot_window.send_values.connect(self.update_values)
            if self.simulate:
                configure_ddc_simulation_cycle(plot_window)
            else:
                plot_window.spin_vmax.setValue(5.0)
                plot_window.spin_umax.setValue(5.0)
            from .excitation_editor import copy_excitation_settings

            copy_excitation_settings(self, plot_window)
            plot_window.exec()
            copy_excitation_settings(plot_window, self)
            result = getattr(plot_window, "last_result", None)
            if result and result.get("ok", True):
                payload = {"rho": result.get("rho"), "data": result.get("data")}
                if "excitation" in result:
                    payload["excitation"] = result["excitation"]
                self.signals.returned.emit(payload)
        except Exception as e:
            err_msg = f"[PYDAQ] Error starting data-driven control:\n{str(e)}"
            warnings.warn(err_msg)
            show_error(err_msg)

    def locate_path(self):
        locate_directory(self, self.path_line_edit)

    def locate_u_file(self):
        """
        Select u data file.
        """

        path = self.locate_data_file("Choose u data file")

        if path and hasattr(self, "lineEdit_u_data_path"):
            self.lineEdit_u_data_path.setText(path)

    def locate_y_file(self):
        """
        Select y data file.
        """

        path = self.locate_data_file("Choose y data file")

        if path and hasattr(self, "lineEdit_y_data_path"):
            self.lineEdit_y_data_path.setText(path)

    def locate_r_file(self):
        """
        Select r data file.
        """

        path = self.locate_data_file("Choose r data file")

        if path and hasattr(self, "lineEdit_r_data_path"):
            self.lineEdit_r_data_path.setText(path)

    def locate_t_file(self):
        """
        Select optional time data file.
        """

        path = self.locate_data_file("Choose time data file")

        if path and hasattr(self, "lineEdit_t_data_path"):
            self.lineEdit_t_data_path.setText(path)

    def locate_data_file(self, caption):
        """
        Select a data file for NCbT.

        The actual loading is performed later in the control dialog.
        """

        file_path, _ = QFileDialog.getOpenFileName(
            self, caption, self.path_line_edit.text(), "PyDAQ data files (*.dat)"
        )

        return file_path

    def update_values(self, rho_text, setpoint):
        """
        Update widget values from the control dialog.

        For PID, this function updated Kp, Ki and Kd.
        For NCbT, the main returned parameter is rho.
        """

        if hasattr(self, "plainTextEdit_rho"):
            self.plainTextEdit_rho.setPlainText(rho_text)

        self.doubleSpinBox_setpoint.setValue(setpoint)

    def getunit(self):
        """Return the selected setpoint label; calibration is identity-scaled."""
        self.unit = self.comboBox_setpoint.currentText()
        self.equationvu = "1*x"
        self.equationuv = "1*x"

    def read_beta_from_ui(self):
        """
        Read beta from the UI.

        beta must be a Python literal list, for example:

            [
                ([1], [1, -1]),
                ([0, 1], [1, -1])
            ]

        ast.literal_eval is used instead of eval.
        """

        if not hasattr(self, "plainTextEdit_beta"):
            raise ValueError("[PYDAQ] Beta field not found in UI.")

        text = self.plainTextEdit_beta.toPlainText().strip()

        if text == "":
            raise ValueError("[PYDAQ] beta cannot be empty.")

        try:
            beta = ast.literal_eval(text)

        except Exception as e:
            raise ValueError(f"[PYDAQ] Error parsing beta: {e}") from e

        self.validate_beta(beta)

        return beta

    def read_num_M_from_ui(self):
        """
        Read reference model numerator from UI.
        """

        if not hasattr(self, "lineEdit_num_M"):
            raise ValueError("[PYDAQ] num_M field not found in UI.")

        text = self.lineEdit_num_M.text().strip()

        if text == "":
            raise ValueError("[PYDAQ] num_M cannot be empty.")

        try:
            return np.asarray(ast.literal_eval(text), dtype=float).flatten()

        except Exception as e:
            raise ValueError(f"[PYDAQ] Error parsing num_M: {e}") from e

    def read_den_M_from_ui(self):
        """
        Read reference model denominator from UI.
        """

        if not hasattr(self, "lineEdit_den_M"):
            raise ValueError("[PYDAQ] den_M field not found in UI.")

        text = self.lineEdit_den_M.text().strip()

        if text == "":
            raise ValueError("[PYDAQ] den_M cannot be empty.")

        try:
            den_M = np.asarray(ast.literal_eval(text), dtype=float).flatten()

        except Exception as e:
            raise ValueError(f"[PYDAQ] Error parsing den_M: {e}") from e

        if len(den_M) == 0 or np.isclose(den_M[0], 0.0):
            raise ValueError("[PYDAQ] Invalid den_M.")

        return den_M

    def read_l_from_ui(self):
        """
        Read NCbT instrument length/order l.
        """

        if hasattr(self, "spinBox_l"):
            return int(self.spinBox_l.value())

        return 20

    def validate_beta(self, beta):
        """
        Validate beta format.

        Expected format:

            beta = [
                ([num_0], [den_0]),
                ([num_1], [den_1]),
                ...
            ]
        """

        if beta is None:
            raise ValueError("[PYDAQ] beta must be provided.")

        if not isinstance(beta, list):
            raise ValueError("[PYDAQ] beta must be a list.")

        if len(beta) == 0:
            raise ValueError("[PYDAQ] beta cannot be empty.")

        for i, basis in enumerate(beta):
            if not isinstance(basis, (list, tuple)) or len(basis) != 2:
                raise ValueError(f"[PYDAQ] beta[{i}] must be (numerator, denominator).")

            numerator, denominator = basis

            numerator = np.asarray(numerator, dtype=float).flatten()
            denominator = np.asarray(denominator, dtype=float).flatten()

            if numerator.size == 0:
                raise ValueError(f"[PYDAQ] beta[{i}] numerator cannot be empty.")

            if denominator.size == 0:
                raise ValueError(f"[PYDAQ] beta[{i}] denominator cannot be empty.")

            if np.isclose(denominator[0], 0.0):
                raise ValueError(f"[PYDAQ] beta[{i}] first denominator coefficient cannot be zero.")
