import ast
import warnings
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget

from pydaq.utils.base import NIDAQ_AVAILABLE, get_default_desktop_path, is_nidaq_available, nidaqmx
from pydaq.utils.ddc_io import estimate_rho_from_files

from ..uis.ui_PyDAQ_data_driven_control_NIDAQ_widget import Ui_NIDAQ_Data_Driven_Control
from .data_driven_control_nidaq_window_dialog import Data_Driven_Control_NIDAQ_Window_Dialog
from .ddc_matrix_inputs import install_matrix_inputs
from .gui_helpers import (
    GuiSignals,
    bind_ddc_simulation_defaults,
    configure_ddc_simulation_cycle,
    offer_ni_inputs,
    restore_device,
    selected_ni_inputs,
    show_error,
)


class Data_Driven_Control_NIDAQ_Widget(QWidget, Ui_NIDAQ_Data_Driven_Control):
    def __init__(self, parent=None, *, skip_device_scan=False):
        super().__init__(parent)
        self.setupUi(self)
        self.signals = GuiSignals()
        # Match the Arduino DDC layout: the equation preview is not used here.
        if hasattr(self, "frame_equation"):
            self.frame_equation.hide()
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
        self.path_line_edit.setText(get_default_desktop_path())
        self.terminal_config_combo.clear()
        self.terminal_config_combo.addItems(["Diff", "RSE", "NRSE"])
        self.terminal_config_combo.currentTextChanged.connect(
            lambda: offer_ni_inputs(self, selected_ni_inputs(self))
        )
        self.reload_devices.clicked.connect(self.reload_devices_handler)
        self.device_combo.currentIndexChanged.connect(self.update_channels)
        self.path_folder_browse.clicked.connect(self.locate_path)
        self.pushButton_start.clicked.connect(self.show_graph_window)
        self.pushButton_confirm.clicked.connect(self.confirm_parameters)
        for button_name, field_name in [
            ("pushButton_load_u", "lineEdit_u_data_path"),
            ("pushButton_load_y", "lineEdit_y_data_path"),
            ("pushButton_load_r", "lineEdit_r_data_path"),
            ("pushButton_load_t", "lineEdit_t_data_path"),
        ]:
            if hasattr(self, button_name) and hasattr(self, field_name):
                getattr(self, button_name).clicked.connect(
                    lambda checked=False, target=field_name: self.locate_data_file(target)
                )
        self.no_simulate_radio.setChecked(True)
        bind_ddc_simulation_defaults(self)
        self.yes_simulate_radio.toggled.connect(self.on_simulate_change)
        self.no_simulate_radio.toggled.connect(self.on_simulate_change)
        # These calibration fields belong to the Arduino workflow and are not
        # consumed by the NI-DAQ DDC implementation.
        for name in (
            "label_unit",
            "widget_unit",
            "label_equation",
            "label_i_equation",
            "widget_equation",
        ):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.hide()
        self.on_simulate_change()
        if not skip_device_scan:
            self.reload_devices_handler()

    def on_simulate_change(self):
        simulate = self.yes_simulate_radio.isChecked()
        # Plant polynomial is only meaningful for the software simulator.
        for name in ("label_system_equation", "label_i_polinomial", "widget_polynomial"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setVisible(simulate)
        # Hardware selection is only needed when running a physical NI device.
        for name in (
            "label_nidaq",
            "widget_nidaq",
            "label_ai_channel",
            "widget_ai_channel",
            "label_ao_channel",
            "widget_ao_channel",
            "label_terminal",
            "widget_terminal_config",
        ):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setVisible(not simulate)

    def _nidaq_info(self):
        self.devices = []
        if is_nidaq_available():
            self.devices = list(nidaqmx.system.System.local().devices)

    def reload_devices_handler(self):
        old = self.device_combo.currentData()
        inputs, output = selected_ni_inputs(self), self.ao_channel_combo.currentText()
        self._nidaq_info()
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        for d in self.devices:
            self.device_combo.addItem(f"{d.product_type} ({d.name})", d.name)
        restore_device(self.device_combo, old)
        self.device_combo.blockSignals(False)
        self.update_channels()
        if old and old == self.device_combo.currentData():
            offer_ni_inputs(self, inputs)
            if self.ao_channel_combo.findText(output) >= 0:
                self.ao_channel_combo.setCurrentText(output)

    def update_channels(self):
        self.ai_channel_combo.clear()
        self.ao_channel_combo.clear()
        name = self.device_combo.currentData()
        if NIDAQ_AVAILABLE and name:
            d = nidaqmx.system.device.Device(name)
            self.ao_channel_combo.addItems(d.ao_physical_chans.channel_names)
        offer_ni_inputs(self)

    def locate_path(self):
        p = QFileDialog.getExistingDirectory(self, "Choose a folder", self.path_line_edit.text())
        if p:
            self.path_line_edit.setText(p)

    def locate_data_file(self, target_name):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose PyDAQ data file", self.path_line_edit.text(), "PyDAQ data files (*.dat)"
        )
        if path:
            getattr(self, target_name).setText(path)

    @staticmethod
    def validate_data_path(path, field_name):
        path = path.strip()
        if not path:
            return
        file_path = Path(path)
        if file_path.suffix.lower() != ".dat":
            raise ValueError(f"Only PyDAQ .dat files are supported for {field_name}.")
        if not file_path.is_file():
            raise ValueError(f"File not found for {field_name}: {path}")

    def _beta(self):
        b = ast.literal_eval(self.plainTextEdit_beta.toPlainText())
        return b

    def _vec(self, w, name):
        try:
            return np.asarray(ast.literal_eval(w.text()), dtype=float).reshape(-1)
        except Exception as exc:
            raise ValueError(f"Invalid {name}. Use list syntax.") from exc

    def confirm_parameters(self):
        try:
            b = self._beta()
            n = self._vec(self.lineEdit_num_M, "num_M")
            d = self._vec(self.lineEdit_den_M, "den_M")
            for field, label in [
                ("lineEdit_u_data_path", "u"),
                ("lineEdit_y_data_path", "y"),
                ("lineEdit_r_data_path", "r"),
                ("lineEdit_t_data_path", "t"),
            ]:
                if hasattr(self, field):
                    self.validate_data_path(getattr(self, field).text(), label)
            self.rho = None
            u, y, r, t = (
                self.lineEdit_u_data_path.text().strip(),
                self.lineEdit_y_data_path.text().strip(),
                self.lineEdit_r_data_path.text().strip(),
                self.lineEdit_t_data_path.text().strip(),
            )
            if not (u or y):
                self.plainTextEdit_rho.setPlainText(
                    f"beta entries: {len(b)}\nnum_M: {n.tolist()}\nden_M: {d.tolist()}"
                )
                return
        except Exception as exc:
            QMessageBox.warning(self, "Configuration", str(exc))
            return
        try:
            _, self.rho, text = estimate_rho_from_files(
                u,
                y,
                r,
                t,
                beta=b,
                num_M=n,
                den_M=d,
                period=self.doubleSpinBox_period.value(),
                l=self.spinBox_l.value(),
                numerator=self.lineEdit_numerator.text().strip(),
                denominator=self.lineEdit_denominator.text().strip(),
                setpoint=self.doubleSpinBox_setpoint.value(),
                unit=self.comboBox_setpoint.currentText(),
            )
            self.plainTextEdit_rho.setPlainText(text)
        except Exception as exc:
            message = f"[PYDAQ] Error estimating data-driven controller:\n{exc}"
            warnings.warn(message, stacklevel=2)
            show_error(message)

    def show_graph_window(self):
        simulate = self.yes_simulate_radio.isChecked()
        if not simulate and not is_nidaq_available():
            QMessageBox.warning(
                self, "NI-DAQ", "NI-DAQmx drivers not found! Please install NI-MAX."
            )
            return
        if not simulate and not self.device_combo.currentData():
            QMessageBox.warning(self, "NI-DAQ", "No NI-DAQ device is available.")
            return
        try:
            w = Data_Driven_Control_NIDAQ_Window_Dialog(self)
            w.prbs_host = self.device_combo.window()
            w.set_parameters(
                self.device_combo.currentData(),
                self.ai_channel_combo.currentText(),
                self.ao_channel_combo.currentText(),
                self.terminal_config_combo.currentText(),
                self.doubleSpinBox_period.value(),
                self.doubleSpinBox_setpoint.value(),
                self._beta(),
                self._vec(self.lineEdit_num_M, "num_M"),
                self._vec(self.lineEdit_den_M, "den_M"),
                self.spinBox_l.value(),
                simulate,
                self.lineEdit_numerator.text(),
                self.lineEdit_denominator.text(),
                self.path_line_edit.text(),
                self.yes_save_radio.isChecked(),
            )
            if simulate:
                configure_ddc_simulation_cycle(w)
            from .excitation_editor import copy_excitation_settings

            copy_excitation_settings(self, w)
            w.exec()
            copy_excitation_settings(w, self)
            if w.result:
                self.signals.returned.emit(w.result)
        except Exception as exc:
            QMessageBox.critical(self, "Data-Driven Control NI-DAQ", str(exc))
