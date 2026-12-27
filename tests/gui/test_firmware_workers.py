"""Run the firmware workers synchronously with simulated ports and CLI responses."""

import subprocess
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from pydaq.guis import firmware_arduino_widget as firmware
from pydaq.utils import arduino_protocol


@pytest.mark.parametrize(
    "platform, machine, archive",
    [
        ("darwin", "arm64", "macOS_ARM64.tar.gz"),
        ("darwin", "x86_64", "macOS_64bit.tar.gz"),
        ("linux", "aarch64", "Linux_ARM64.tar.gz"),
        ("win32", "AMD64", "Windows_64bit.zip"),
    ],
)
def test_cli_platform_and_cache_are_selected_together(
    monkeypatch, tmp_path, platform, machine, archive
):
    monkeypatch.setattr(firmware, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(firmware.platform, "machine", lambda: machine)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    url, suffix = firmware._arduino_cli_download_url()
    assert url.endswith(archive) and archive.endswith(suffix)
    cache = tmp_path / ("local" if platform == "win32" else "cache")
    assert firmware._get_cache_tools_dir() == cache / "pydaq" / "tools"


def test_windows_archive_extracts_only_the_expected_executable(monkeypatch, tmp_path):
    monkeypatch.setattr(firmware, "sys", SimpleNamespace(platform="win32"))
    archive = BytesIO()
    with ZipFile(archive, "w") as bundle:
        bundle.writestr("README", b"notes")
    monkeypatch.setattr(
        firmware.urllib.request, "urlopen", lambda *a, **kw: BytesIO(archive.getvalue())
    )
    with pytest.raises(FileNotFoundError, match="arduino-cli.exe"):
        firmware._download_arduino_cli(tmp_path)
    with ZipFile(archive, "a") as bundle:
        bundle.writestr("tools/arduino-cli.exe", b"test binary")
    cli = Path(firmware._download_arduino_cli(tmp_path))
    assert cli.read_bytes() == b"test binary"
    assert list(tmp_path.glob("README")) == []


@pytest.mark.parametrize(
    "response, expected",
    [
        ("nano", ("NANO_OLD",)),
        ("ambiguous", ("UNO", "NANO_NEW")),
        ("timeout", ()),
        ("not_found", ()),
        ("no_tool", ()),
        ("unrecognized", ()),
    ],
)
def test_cli_only_uploads_after_unique_read_only_probe(monkeypatch, native_cli, response, expected):
    commands = []

    def run(args, **kwargs):
        commands.append(args)
        if "-n" in args:
            if response == "timeout":
                raise subprocess.TimeoutExpired(args, 3)
            if response == "not_found":
                raise FileNotFoundError()
            assert "-U" not in args and "-F" not in args
            baud = args[args.index("-b") + 1]
            match = "atmega328p" in args and (response, baud) in {
                ("nano", "57600"),
                ("ambiguous", "115200"),
            }
            return SimpleNamespace(returncode=int(not match))
        path = "" if response == "no_tool" else "runtime.tools.avrdude.path=/fake"
        return SimpleNamespace(returncode=0, stdout="arduino:avr\n" + path, stderr=b"")

    monkeypatch.setattr(subprocess, "run", run)
    worker = firmware.FirmwareUploadWorker("COM1")
    found = []
    worker.models_found.connect(found.append)
    worker.run()
    assert found == [expected]
    uploads = [args for args in commands if args[1] == "upload"]
    if len(expected) == 1:
        assert len(uploads) == 1 and firmware.BOARDS[expected[0]][1] in uploads[0]
    else:
        assert not uploads


@pytest.mark.parametrize(
    "error, message",
    [
        (None, "verified"),
        (OSError("busy"), "busy"),
        (RuntimeError("bad negotiation"), "bad negotiation"),
    ],
)
def test_firmware_check_reports_connection_and_protocol_errors(
    arduino, monkeypatch, error, message
):
    def negotiate(*args):
        if error:
            raise error
        return SimpleNamespace(board="UNO")

    monkeypatch.setattr(arduino_protocol, "negotiate_timing", negotiate)
    worker = firmware.FirmwareCheckWorker("COM1")
    worker.run()
    assert worker.ready == (error is None)
    assert message in worker.message
    assert not arduino.is_open


@pytest.mark.parametrize("action", ["close", "invalidate"])
def test_workbench_interrupts_a_pending_probe_and_discards_its_result(qtbot, monkeypatch, action):
    from unittest.mock import Mock

    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    window.show()
    port = desk.form.device_combo.currentData()
    probe = Mock(port=port, ready=True)
    desk._firmware_worker = probe
    desk._discard_firmware_result = False
    for method in ("open_benchmarking_arduino", "open_firmware_upload_arduino"):
        monkeypatch.setattr(window, method, lambda: pytest.fail("The probe still owns the port"))
    desk.benchmark()
    desk.setup()
    if action == "close":
        assert not window.close()
        assert window.isVisible()
    else:
        desk._reset_firmware_precheck()
    probe.requestInterruption.assert_called_once()
    desk._firmware_precheck_finished()
    probe.deleteLater.assert_called_once()
    assert desk._firmware_worker is None and port not in desk._firmware_checks
    assert window.isVisible() == (action != "close")
    if action == "invalidate":
        desk.enable_firmware_precheck()
        desk.firmware_checked(port, True)
        assert desk._firmware_checks[port] and desk.verified_port == port


def test_identity_probe_warms_clock_cache_for_unique_pydaq4_board(monkeypatch):
    import serial
    import serial.tools.list_ports

    from pydaq.utils import arduino_blocks

    arduino_blocks.clear_board_cache()
    device = SimpleNamespace(
        device="COM9", serial_number="UNO-PRECHECK-1", vid=0x2341, pid=0x0043, location="1-4"
    )
    monkeypatch.setattr(serial.tools.list_ports, "comports", lambda *a, **k: [device])

    class FakePort:
        def __init__(self, **kw):
            self.port = None
            self.timeout = kw.get("timeout", 1.0)
            self.dtr = self.rts = True
            self._lines = []

        def open(self):
            pass

        def close(self):
            pass

        def read(self, n):
            return b""

        def write(self, data):
            if data == b"V\n":
                self._lines.append(b"PYDAQ2.1,PYDAQ4.1\n")
            elif data.startswith(b"T:"):
                session = data[2:].strip()
                self._lines.append(b"PYDAQ3," + session + b",UNO,6,20\n")

        def readline(self):
            return self._lines.pop(0) if self._lines else b""

    calibrated = []

    def fake_calibrate(port, session, *, stopped=None):
        calibrated.append((port.port, port.pydaq_version, callable(stopped)))
        key = arduino_blocks._board_cache_key(port)
        arduino_blocks._BOARD_CACHE.setdefault(key, {})["tick_us"] = 1.0012
        return 1.0012

    real_calibrate = arduino_blocks.calibrate_clock
    monkeypatch.setattr(serial, "Serial", FakePort)
    monkeypatch.setattr(arduino_blocks, "calibrate_clock", fake_calibrate)

    worker = firmware.FirmwareCheckWorker("COM9", identity_only=True)
    worker.run()
    assert worker.ready is True and worker.board == "UNO"
    assert calibrated == [("COM9", "PYDAQ4.1", True)]
    assert (
        real_calibrate(
            SimpleNamespace(port="COM9", pydaq_version="PYDAQ4.1"), 99, stopped=lambda: True
        )
        == 1.0012
    )
    arduino_blocks.clear_board_cache()
    assert (
        real_calibrate(
            SimpleNamespace(port="COM9", pydaq_version="PYDAQ4.1"), 99, stopped=lambda: True
        )
        is None
    )
