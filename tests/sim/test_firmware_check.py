import importlib.resources
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from pydaq.guis import firmware_arduino_widget as firmware

pytestmark = pytest.mark.usefixtures("native_cli", "bundled_files")


class FakeCli:
    """Stands in for subprocess.run calling arduino-cli."""

    def __init__(self):
        self.calls, self.fail, self.installed, self.stderr = [], None, False, b"boom"

    def __call__(self, command, **kwargs):
        self.executable, *args = command
        self.calls.append(args)
        step = " ".join(args[:2]) if args[0] == "core" else args[0]
        return SimpleNamespace(
            returncode=int(step == self.fail),
            stdout="arduino:avr" if self.installed else "",
            stderr=self.stderr,
        )


@pytest.fixture
def cli(monkeypatch):
    fake = FakeCli()
    monkeypatch.setattr(subprocess, "run", fake)
    return fake


def upload():
    worker = firmware.FirmwareUploadWorker("COM3", fqbn="arduino:avr:nano")
    steps, finished = [], []
    worker.step_reached.connect(steps.append)
    worker.finished_upload.connect(lambda ok, message: finished.append((ok, message)))
    worker.run()
    return steps, finished[0]


@pytest.mark.parametrize("installed", [False, True])
def test_upload_sequence(cli, installed):
    cli.installed = installed
    steps, (ok, message) = upload()
    assert ok and "successfully" in message and steps == [20, 60, 84, 100]
    names = [a[0] if a[0] != "core" else f"core {a[1]}" for a in cli.calls]
    install = [] if installed else ["core install"]
    assert names == ["config", "core update-index", "core list", *install, "compile", "upload"]
    assert cli.calls[-1][:5] == ["upload", "-p", "COM3", "--fqbn", "arduino:avr:nano"]
    assert cli.calls[-1][5].endswith("arduino_code.ino")


@pytest.mark.parametrize(
    "step, message",
    [("core install", "Core installation"), ("compile", "Compilation"), ("upload", "Upload failed")],
)
def test_failed_step(cli, step, message):
    cli.fail = step
    _, (ok, text) = upload()
    assert not ok and text.startswith(message) and "boom" in text


def test_blocked_port(cli):
    cli.fail, cli.stderr = "upload", b"can't open device: Access is denied"
    assert "is blocked" in upload()[1][1]


def test_unexpected_error(monkeypatch):
    def crash(*args, **kwargs):
        raise OSError("no exec")

    monkeypatch.setattr(subprocess, "run", crash)
    assert upload()[1] == (False, "Unexpected worker error: no exec")


@pytest.mark.parametrize(
    "present, message", [([], "arduino-cli"), (["arduino-cli.exe"], "sketch not found")]
)
def test_missing_files(monkeypatch, tmp_path, present, message):
    for name in present:
        (tmp_path / name).write_text("")
    monkeypatch.setattr(firmware, "files", lambda package: tmp_path)
    if not present:  # not installed on the system either
        monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    _, (ok, text) = upload()
    assert not ok and message in text


def test_cli_is_shipped_with_the_package():
    assert os.path.isfile(firmware.files("pydaq.tools") / "arduino-cli.exe")


@pytest.mark.xfail(sys.platform != "win32", strict=True, reason="M3: see bugs_para_corrigir.md")
def test_uses_a_native_cli(cli):
    upload()
    assert cli.executable.endswith(".exe") is (sys.platform == "win32")


@pytest.mark.xfail(sys.version_info < (3, 10), strict=True, reason="B39: see bugs_para_corrigir.md")
def test_upload_finds_the_bundled_files(cli, monkeypatch):
    monkeypatch.setattr(firmware, "files", importlib.resources.files, raising=False)  # no workaround
    _, (ok, message) = upload()
    assert ok, message
