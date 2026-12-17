import subprocess
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox

from pydaq.guis.firmware_arduino_widget import FirmwareUploadWidget

pytestmark = pytest.mark.usefixtures("native_cli", "bundled_files")


@pytest.fixture
def widget(qtbot):
    window = FirmwareUploadWidget()
    qtbot.addWidget(window)
    return window


def fake_cli(monkeypatch, fail=None):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=int(command[1] == fail), stdout="", stderr=b"boom")

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def upload(widget, qtbot):
    widget.upload_button.released.emit()
    assert not widget.upload_button.isEnabled()
    qtbot.waitUntil(widget.upload_button.isEnabled, timeout=5000)


def test_successful_upload_with_the_chosen_board(widget, qtbot, monkeypatch, errors):
    calls = fake_cli(monkeypatch)
    widget.board_combo.setCurrentText("Arduino Mega 2560")
    upload(widget, qtbot)
    assert calls[-1][1:6] == ["upload", "-p", "COM1", "--fqbn", "arduino:avr:mega:cpu=atmega2560"]
    assert widget.upload_button.text() == "Finished" and widget.progressBar.value() == 100
    assert "successfully" in errors[0]
    widget.show()
    widget.upload_button.released.emit()
    assert not widget.isVisible()


def test_upload_uses_port_device(qtbot, monkeypatch, equal_boards):
    """Firmware upload must use the device of the selected item, not port.name (B43)."""
    window = FirmwareUploadWidget()
    qtbot.addWidget(window)
    window.device_combo.setCurrentIndex(1)
    equal_boards.insert(0, equal_boards[0])  # another board plugged in after the scan
    calls = fake_cli(monkeypatch)
    upload(window, qtbot)
    assert calls[-1][1:4] == ["upload", "-p", "/dev/ttyACM2"]


def test_failed_upload_can_be_retried(widget, qtbot, monkeypatch, errors):
    fake_cli(monkeypatch, fail="compile")
    upload(widget, qtbot)
    assert widget.upload_button.text() == "Retry" and widget.progressBar.value() == 0
    assert widget.board_combo.isEnabled() and "Compilation failed" in errors[0]


def test_no_port(widget, monkeypatch, errors):
    widget.device_combo.clear()
    widget.upload_button.released.emit()
    assert "valid COM port" in errors[0]


def test_reload_ports(widget):
    widget.device_combo.clear()
    widget.reload_devices.released.emit()
    assert widget.device_combo.currentText() == "Fake Arduino (COM1)"


def test_phantom_na_ports_are_filtered_out(widget, monkeypatch):
    """Linux phantom ttyS* ports (description='n/a', hwid='n/a') must be hidden from COM dropdowns."""
    import serial.tools.list_ports

    ports = [
        SimpleNamespace(device="/dev/ttyS0", description="n/a", hwid="n/a"),
        SimpleNamespace(device="/dev/ttyS1", description="n/a", hwid="n/a"),
        SimpleNamespace(device="/dev/ttyACM0", description="ttyACM0", hwid="USB VID:PID=2341:0043"),
    ]
    monkeypatch.setattr(serial.tools.list_ports, "comports", lambda *a, **k: list(ports))
    widget.reload_devices.released.emit()
    assert widget.device_combo.count() == 1
    assert widget.device_combo.currentData() == "/dev/ttyACM0"
    assert widget.device_combo.currentText() == "ttyACM0 (/dev/ttyACM0)"


def test_progress_bar_is_smooth(widget):
    widget.smooth_timer.start(1000)
    widget._on_step_reached(100)
    for _ in range(100):
        widget._animate_progress()
    assert widget.progressBar.value() == 100 and not widget.smooth_timer.isActive()


def test_firmware_widget_timer_parent_and_close_event_guards_running_worker(widget):
    """smooth_timer must be parented to widget and closeEvent must block while worker is running (B78)."""
    from PySide6.QtGui import QCloseEvent

    assert widget.smooth_timer.parent() is widget

    class FakeWorker:
        def __init__(self, running):
            self._running = running
        def isRunning(self):
            return self._running

    widget.smooth_timer.start(100)
    widget.worker = FakeWorker(True)
    ev_running = QCloseEvent()
    widget.closeEvent(ev_running)
    assert not ev_running.isAccepted()

    widget.worker = FakeWorker(False)
    ev_idle = QCloseEvent()
    widget.closeEvent(ev_idle)
    assert ev_idle.isAccepted() and not widget.smooth_timer.isActive()


def test_workbench_replacement_port_needs_confirmation(widget, monkeypatch):
    monkeypatch.setenv("PYDAQ_WORKBENCH", "1")
    replacement = SimpleNamespace(device="COM9", description="Uno")
    monkeypatch.setattr("pydaq.guis.gui_helpers.list_serial_ports", lambda: [replacement])
    for _ in range(2):
        widget.reload_devices.click()
        assert widget.device_combo.currentData() == "COM9"
        assert not widget.upload_button.isEnabled()
    widget.device_combo.activated.emit(0)
    assert widget.upload_button.isEnabled()
