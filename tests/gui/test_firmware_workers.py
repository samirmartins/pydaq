"""Run the firmware workers synchronously with simulated ports and CLI responses."""

from io import BytesIO
from pathlib import Path
import subprocess
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from pydaq.guis import firmware_arduino_widget as firmware
from pydaq.utils import arduino_protocol


@pytest.mark.parametrize("platform, machine, archive", [
    ("darwin", "arm64", "macOS_ARM64.tar.gz"), ("darwin", "x86_64", "macOS_64bit.tar.gz"),
    ("linux", "aarch64", "Linux_ARM64.tar.gz"), ("win32", "AMD64", "Windows_64bit.zip"),
])
def test_cli_platform_and_cache_are_selected_together(monkeypatch, tmp_path, platform, machine, archive):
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
    monkeypatch.setattr(firmware.urllib.request, "urlopen", lambda *a, **kw: BytesIO(archive.getvalue()))
    with pytest.raises(FileNotFoundError, match="arduino-cli.exe"):
        firmware._download_arduino_cli(tmp_path)
    with ZipFile(archive, "a") as bundle:
        bundle.writestr("tools/arduino-cli.exe", b"test binary")
    cli = Path(firmware._download_arduino_cli(tmp_path))
    assert cli.read_bytes() == b"test binary"
    assert list(tmp_path.glob("README")) == []


@pytest.mark.parametrize("response, expected", [
    ("nano", ("NANO_OLD",)), ("ambiguous", ("UNO", "NANO_NEW")), ("timeout", ()),
    ("not_found", ()), ("no_tool", ()), ("unrecognized", ()),
])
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
            match = "atmega328p" in args and (response, baud) in {("nano", "57600"), ("ambiguous", "115200")}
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


@pytest.mark.parametrize("error, message", [
    (None, "verified"), (OSError("busy"), "busy"), (RuntimeError("bad negotiation"), "bad negotiation"),
])
def test_firmware_check_reports_connection_and_protocol_errors(arduino, monkeypatch, error, message):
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
