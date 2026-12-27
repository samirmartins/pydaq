"""Secondary dialogs use the same plain wording as the workbench."""

import pytest
from PySide6 import QtWidgets

from pydaq.guis.benchmarking_widget import BenchmarkingNIWidget, BenchmarkingWidget
from pydaq.guis.data_driven_control_nidaq_window_dialog import (
    Data_Driven_Control_NIDAQ_Window_Dialog,
)
from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog
from pydaq.guis.digital_filters_nidaq_widget import Digital_Filters_NIDAQ_Widget
from pydaq.guis.lqr_matrices_widget import Select_LQR_Matrices_Widget
from pydaq.guis.lqr_reference_widget import Select_LQR_Reference_Widget
from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog
from pydaq.guis.prbs_config_widget import PRBSConfig_W
from pydaq.guis.system_identification_settings_widget import SysIdentConfig_W

DIALOGS = (
    PID_Control_Window_Dialog,
    Data_Driven_Control_Window_Dialog,
    Data_Driven_Control_NIDAQ_Window_Dialog,
    Digital_Filters_NIDAQ_Widget,
    PRBSConfig_W,
    SysIdentConfig_W,
    Select_LQR_Matrices_Widget,
    Select_LQR_Reference_Widget,
    BenchmarkingWidget,
    BenchmarkingNIWidget,
)
OLD = (
    "Controler",
    "Fillter",
    "Mutiple",
    "TextLabel",
    "True",
    "False",
    "AI channels",
    "AO channels",
    "Sampling period",
    "START COMPLETE CYCLE",
)


def texts(dialog):
    widgets = (
        dialog.findChildren(QtWidgets.QLabel)
        + dialog.findChildren(QtWidgets.QAbstractButton)
        + dialog.findChildren(QtWidgets.QGroupBox)
    )
    for widget in widgets:
        text = widget.title() if isinstance(widget, QtWidgets.QGroupBox) else widget.text()
        if widget.isVisibleTo(dialog) and text.strip() and not text.lstrip().startswith("<"):
            yield widget, text.strip()


@pytest.mark.parametrize("cls", DIALOGS, ids=lambda cls: cls.__name__)
def test_dialogs_use_plain_wording(qtbot, cls):
    dialog = cls()
    qtbot.addWidget(dialog)
    for widget, text in texts(dialog):
        assert not text.endswith((":", "?")) and " :" not in text, text
        assert not any(word in text for word in OLD), text
        if isinstance(widget, QtWidgets.QPushButton):
            assert not (text.isupper() and len(text) > 1), text
    if hasattr(dialog, "reload_devices"):
        assert dialog.reload_devices.text() == "Refresh"
        assert dialog.reload_devices.maximumWidth() >= dialog.reload_devices.sizeHint().width()


def test_pid_window_buttons_keep_sentence_case(qtbot):
    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    assert (dialog.pushButton_startstop.text(), dialog.pushButton_close.text()) == ("Stop", "Close")


def test_benchmark_introduction_is_short(qtbot):
    dialog = BenchmarkingWidget()
    qtbot.addWidget(dialog)
    assert len(dialog.label_2.text()) < 220
