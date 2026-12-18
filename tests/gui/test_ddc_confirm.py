"""Data-driven control: Start runs the controller that Confirm estimated from the files."""

import numpy as np
import pytest
from scipy.signal import lfilter

from fakes import Plant
from pydaq.guis import data_driven_control_arduino_widget as arduino_tab
from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog as ArduinoDialog
from pydaq.utils.signals import Signal

NUM_M, DEN_M = [0, 0, 0, 0.2], [1, -1.2, 0.4]


@pytest.fixture
def tab(qtbot, tmp_path):
    widget = arduino_tab.Data_Driven_Control_Arduino_Widget()
    qtbot.addWidget(widget)
    widget.lineEdit_num_M.setText(repr(NUM_M))
    widget.lineEdit_den_M.setText(repr(DEN_M))
    widget.lineEdit_numerator.setText("[0, 0.2]")
    widget.lineEdit_denominator.setText("[1, -0.8]")
    widget.doubleSpinBox_period.setValue(.01)
    widget.path_line_edit.setText(str(tmp_path))
    u = np.array(Signal(6, 101).prbs_final(cycles=600, ao_max=4), float)
    np.savetxt(tmp_path / "u.dat", u)
    np.savetxt(tmp_path / "y.dat", lfilter([0, 0.2], [1, -0.8], u))
    widget.lineEdit_u_data_path.setText(str(tmp_path / "u.dat"))
    widget.lineEdit_y_data_path.setText(str(tmp_path / "y.dat"))
    return widget


@pytest.fixture(params=["simulation", "arduino"])
def board(request, tab, arduino, clock):
    if request.param == "simulation":
        tab.yes_simulate_radio.click()
    else:
        arduino._stream_period_us = 10000
        arduino.plant = Plant(0.8, 0.2, inputs=(9,))
        tab.ao_channel_combo.setCurrentText("D9")
    return request.param


def run_start(tab, qtbot, monkeypatch):
    """Click Start on the tab, then start the experiment in the window it opens."""
    opened = []
    monkeypatch.setattr(ArduinoDialog, "exec", lambda self: opened.append(self))
    tab.pushButton_start.clicked.emit()
    window = opened[0]
    qtbot.addWidget(window)
    window.spin_collection_time.setValue(1)
    window.spin_control_time.setValue(.5)
    with qtbot.capture_exceptions():
        window.button_start.click()
        qtbot.waitUntil(lambda: window.last_result is not None and window.thread is None, timeout=20000)
    window.timer.stop()
    return window.last_result


def test_start_controls_with_the_confirmed_rho(tab, board, qtbot, monkeypatch, errors):
    tab.pushButton_confirm.released.emit()
    confirmed = np.array(tab.rho, float)
    result = run_start(tab, qtbot, monkeypatch)
    assert not errors and result["ok"]
    np.testing.assert_allclose(result["rho"], confirmed)
    data = result["data"]
    assert len(data["collection_time"]) == 0  # no new PRBS collection
    assert len(data["control_time"]) == 51


def test_start_runs_the_complete_cycle_once_the_form_changes(tab, board, qtbot, monkeypatch, errors):
    tab.pushButton_confirm.released.emit()
    confirmed = np.array(tab.rho, float)
    tab.plainTextEdit_beta.setPlainText(repr([([0] * i + [1], [1, -1]) for i in range(4)]))
    result = run_start(tab, qtbot, monkeypatch)
    assert not errors and result["ok"]
    assert len(result["data"]["collection_time"]) == 101 and len(result["rho"]) == 4 != len(confirmed)
