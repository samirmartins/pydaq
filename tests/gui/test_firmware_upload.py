import subprocess
from types import SimpleNamespace

import pytest

from pydaq.guis.firmware_arduino_widget import FirmwareUploadWidget

pytestmark = pytest.mark.usefixtures("native_cli", "bundled_files", "arduino")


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
    monkeypatch.setattr(
        "pydaq.utils.arduino_protocol.negotiate_timing",
        lambda *_: SimpleNamespace(board="MEGA2560"),
    )
    calls = fake_cli(monkeypatch)
    widget.board_combo.setCurrentText("Arduino Mega 2560")
    upload(widget, qtbot)
    assert calls[-1][1:6] == ["upload", "-p", "COM1", "--fqbn", "arduino:avr:mega:cpu=atmega2560"]
    assert widget.upload_button.text() == "Finished" and widget.progressBar.value() == 100
    assert "successfully" in errors[0]
    widget.show()
    widget.upload_button.released.emit()
    assert not widget.isVisible()


def test_usb_model_tracks_selected_port_and_refresh(widget, monkeypatch):
    ports = [
        SimpleNamespace(device="COM1", description="USB", vid=0x2341, pid=0x0043),
        SimpleNamespace(device="COM2", description="USB", vid=0x2A03, pid=0x0042),
    ]
    monkeypatch.setattr("pydaq.guis.gui_helpers.list_serial_ports", lambda: ports)
    widget.update_com_ports()
    assert widget.board_combo.count() == 1 and widget.board_combo.currentText() == "Arduino Uno"
    widget.select_port("COM2")
    assert (
        widget.board_combo.count() == 1 and widget.board_combo.currentText() == "Arduino Mega 2560"
    )
    ports[1].pid = 0x8036
    widget.update_com_ports()
    assert (
        widget.board_combo.count() == 1 and widget.board_combo.currentText() == "Arduino Leonardo"
    )


@pytest.mark.parametrize(
    "chip, baud, target",
    [
        ("atmega2560", "115200", "arduino:avr:mega:cpu=atmega2560"),
        ("atmega1280", "57600", "arduino:avr:mega:cpu=atmega1280"),
        ("atmega328p", "57600", "arduino:avr:nano:cpu=atmega328old"),
        ("atmega328p", "115200", None),
        (None, None, None),
    ],
)
def test_generic_usb_requires_unique_signature_or_user_choice(
    widget, qtbot, monkeypatch, chip, baud, target
):
    board = {"atmega2560": "MEGA2560", "atmega1280": "MEGA1280"}.get(chip, "NANO")
    monkeypatch.setattr(
        "pydaq.utils.arduino_protocol.negotiate_timing", lambda *_: SimpleNamespace(board=board)
    )
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        if "-n" in command:
            assert "-U" not in command and "-F" not in command
            probe = command[command.index("-p") + 1], command[command.index("-b") + 1]
            return SimpleNamespace(returncode=int(probe != (chip, baud)))
        return SimpleNamespace(
            returncode=0, stdout="runtime.tools.avrdude.path=/tools/avr", stderr=b""
        )

    monkeypatch.setattr(subprocess, "run", run)
    assert widget.board_combo.currentIndex() == -1
    upload(widget, qtbot)
    if target:
        assert widget.board_combo.count() == 1 and widget.board_combo.currentData() == target
        assert all(c[c.index("--fqbn") + 1] == target for c in calls[-2:])
        assert calls[-1][1:4] == ["upload", "-p", "COM1"]
    else:
        assert all(c[1] != "upload" for c in calls)
        assert widget.board_combo.currentIndex() == -1
        assert widget.board_combo.count() == (2 if chip else 6)
        widget.board_combo.setCurrentText("Arduino Nano (New Bootloader)")
        upload(widget, qtbot)
        assert calls[-1][1:6] == ["upload", "-p", "COM1", "--fqbn", "arduino:avr:nano"]


def test_upload_uses_port_device(qtbot, monkeypatch, equal_boards):
    """Firmware upload must use the device of the selected item, not port.name (B43)."""
    window = FirmwareUploadWidget()
    qtbot.addWidget(window)
    window.device_combo.setCurrentIndex(1)
    window.board_combo.setCurrentText("Arduino Uno")
    equal_boards.insert(0, equal_boards[0])  # another board plugged in after the scan
    calls = fake_cli(monkeypatch)
    upload(window, qtbot)
    assert calls[-1][1:4] == ["upload", "-p", "/dev/ttyACM2"]


def test_failed_upload_can_be_retried(widget, qtbot, monkeypatch, errors):
    widget.board_combo.setCurrentText("Arduino Uno")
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


def test_single_port_after_refresh_is_ready_and_label_fits(widget, qtbot, monkeypatch):
    from PySide6.QtWidgets import QStyle, QStyleOptionButton

    ports = []
    monkeypatch.setattr("pydaq.guis.gui_helpers.list_serial_ports", lambda: ports)
    widget.update_com_ports()
    widget.show()
    qtbot.waitExposed(widget)
    assert not widget.upload_button.isEnabled()
    ports.append(SimpleNamespace(device="COM9", description="Uno", vid=0x2341, pid=0x0043))
    widget.reload_devices.click()
    button = widget.upload_button
    assert widget.device_combo.currentData() == "COM9"
    assert button.isEnabled() and widget.check_button.isEnabled()
    option = QStyleOptionButton()
    button.initStyleOption(option)
    area = button.style().subElementRect(QStyle.SE_PushButtonContents, option, button)
    assert area.width() >= button.fontMetrics().horizontalAdvance(button.text())
    calls = fake_cli(monkeypatch)
    upload(widget, qtbot)
    assert calls[-1][2:4] == ["-p", "COM9"]


@pytest.mark.parametrize(
    "reply, ready", [(b"PYDAQ2.1\n", True), (b"old\n", False), (b"PYDAQ2.1\n", False)]
)
def test_explicit_firmware_check_releases_port_without_upload(
    widget, qtbot, monkeypatch, reply, ready
):
    from unittest.mock import MagicMock

    from pydaq.utils.arduino_protocol import BAUD_RATE_V2, HANDSHAKE_CMD

    port = MagicMock()
    monkeypatch.setattr("secrets.randbits", lambda bits: 123)
    port.readline.side_effect = [reply, b"PYDAQ3,123,UNO" if ready else b""] + [b""] * 20
    connect = MagicMock(return_value=port)
    monkeypatch.setattr("serial.Serial", connect)
    widget.reload_devices.click()
    widget.board_combo.setCurrentIndex(2)
    connect.assert_not_called()
    with qtbot.waitSignal(widget.firmware_checked, timeout=3000) as signal:
        widget.check_button.click()
        assert not widget.upload_button.isEnabled()
        assert not widget.cancel_button.isEnabled()
    assert signal.args == ["COM1", ready]
    if ready:
        assert widget.board_combo.count() == 1 and widget.board_combo.currentText() == "Arduino Uno"
    connect.assert_called_once_with("COM1", BAUD_RATE_V2, timeout=1, write_timeout=1)
    port.write.assert_called_with(b"T:123\n" if reply.startswith(b"PYDAQ") else HANDSHAKE_CMD)
    port.close.assert_called_once()
    assert (
        "verified" if ready else "PYDAQ3" if reply.startswith(b"PYDAQ") else "not detected"
    ) in widget.context.text()
    if ready:
        assert "PYDAQ3 · UNO" in widget.context.text()
    elif not reply.startswith(b"PYDAQ"):
        assert "bootloader" in widget.context.text()
    assert widget.upload_button.isEnabled() and widget.cancel_button.isEnabled()
    qtbot.waitUntil(lambda: not widget._checker.isRunning(), timeout=3000)


@pytest.mark.parametrize(
    ("traffic", "replies", "ready", "commands"),
    [
        (b"", [b"PYDAQ2.1,PYDAQ4.1\n"], True, [b"V\n"]),
        (b"", [b"", b"PYDAQ2.1,PYDAQ4.1\n"], True, [b"V\n", b"V\n"]),
        (b"", [b"", b"", b"PYDAQ2.1,PYDAQ4.1\r\n"], True, [b"V\n"] * 3),
        (b"", [b"", b"", b""], False, [b"V\n"] * 3),
        (b"", [b"PYDAQ2.1\n", b"PYDAQ3-S1\n"], True, [b"V\n", b"H\n"]),
        (b"", [b"PYDAQ2.1\n", b""], False, [b"V\n", b"H\n"]),
        (b"", [b"other firmware\n"], False, [b"V\n"]),
        (b"\xaa", [], False, []),
    ],
)
def test_startup_probe_uses_version_queries_on_an_idle_port(
    monkeypatch, traffic, replies, ready, commands
):
    from unittest.mock import MagicMock

    from pydaq.guis.firmware_arduino_widget import FirmwareCheckWorker

    connection = MagicMock()
    connection.read.return_value = traffic
    connection.readline.side_effect = replies
    monkeypatch.setattr("serial.Serial", MagicMock(return_value=connection))
    worker = FirmwareCheckWorker("COM1", identity_only=True)
    monkeypatch.setattr(worker, "msleep", lambda delay: None)
    worker.run()
    assert worker.ready is ready
    written = [call.args[0] for call in connection.write.call_args_list]
    if ready:
        assert written[:-1] == commands and written[-1].startswith(b"T:")
    else:
        assert written == commands
    assert connection.dtr is False and connection.rts is False
    connection.open.assert_called_once()
    connection.close.assert_called_once()


def test_startup_probe_leaves_a_busy_port_unverified(monkeypatch):
    from unittest.mock import MagicMock

    from pydaq.guis.firmware_arduino_widget import FirmwareCheckWorker

    connection = MagicMock()
    connection.open.side_effect = OSError("Port busy")
    monkeypatch.setattr("serial.Serial", MagicMock(return_value=connection))
    worker = FirmwareCheckWorker("COM1", identity_only=True)
    worker.run()
    assert not worker.ready
    connection.write.assert_not_called()
    connection.close.assert_called_once()


def test_busy_port_does_not_suggest_missing_firmware(widget, qtbot, monkeypatch):
    def busy(*args, **kwargs):
        raise OSError("Access denied")

    monkeypatch.setattr("serial.Serial", busy)
    with qtbot.waitSignal(widget.firmware_checked) as signal:
        widget.check_button.click()
    assert signal.args == ["COM1", False]
    assert "Access denied" in widget.context.text()
    assert widget.check_button.isEnabled()


def test_firmware_guidance_tracks_target_and_progress(widget, qtbot, monkeypatch, errors, arduino):
    arduino.legacy_firmware = True
    assert widget.reload_devices.text() == "Refresh"
    assert "replaces" in widget.label_2.text()
    assert "reset" in widget.label_2.text()
    fake_cli(monkeypatch)
    widget.board_combo.setCurrentText("Arduino Uno")
    upload(widget, qtbot)
    assert "Check firmware" in widget.context.text()
    assert "not detected" in errors[-1]
    widget.board_combo.setCurrentIndex(1)
    assert widget.progressBar.value() == 0
    assert widget.upload_button.text() == "Upload firmware"
    widget.device_combo.clear()
    assert not widget.upload_button.isEnabled() and not widget.check_button.isEnabled()
    assert "Refresh" in widget.context.text()


@pytest.mark.parametrize("stop_at", ["before retry", "during reply"])
def test_cancelled_firmware_probe_discards_late_replies(monkeypatch, stop_at):
    from unittest.mock import MagicMock

    from pydaq.guis.firmware_arduino_widget import FirmwareCheckWorker

    connection = MagicMock()
    connection.read.return_value = b""
    connection.readline.return_value = b"" if stop_at == "before retry" else b"PYDAQ2.1,PYDAQ4.1\n"
    monkeypatch.setattr("serial.Serial", MagicMock(return_value=connection))
    worker = FirmwareCheckWorker("COM1", identity_only=True)
    monkeypatch.setattr(worker, "msleep", lambda delay: None)
    monkeypatch.setattr(worker, "isInterruptionRequested", lambda: connection.readline.called)
    worker.run()
    assert not worker.ready
    connection.write.assert_called_once_with(b"V\n")
    connection.close.assert_called_once()
