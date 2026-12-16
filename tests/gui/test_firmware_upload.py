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


def test_upload_uses_port_device(qtbot, monkeypatch):
    """Firmware upload must pass port.device (e.g. /dev/ttyACM0), not port.name (B43)."""
    import serial.tools.list_ports

    posix_port = SimpleNamespace(name="ttyACM0", device="/dev/ttyACM0", description="Arduino Uno")
    monkeypatch.setattr(serial.tools.list_ports, "comports", lambda *a, **k: [posix_port])
    window = FirmwareUploadWidget()
    qtbot.addWidget(window)
    calls = fake_cli(monkeypatch)
    upload(window, qtbot)
    assert calls[-1][1:4] == ["upload", "-p", "/dev/ttyACM0"]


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
