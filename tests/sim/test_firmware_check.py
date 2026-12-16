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
    "present, message", [([], "arduino-cli"), (["tools/arduino-cli.exe"], "sketch not found")]
)
def test_missing_files(monkeypatch, tmp_path, present, message):
    for name in present:
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("")
    monkeypatch.setattr(firmware, "files", lambda package: tmp_path)
    if not present:  # not installed on the system either
        monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    _, (ok, text) = upload()
    assert not ok and message in text


def test_cli_is_shipped_with_the_package():
    assert os.path.isfile(firmware.files("pydaq") / "tools" / "arduino-cli.exe")


@pytest.mark.xfail(sys.platform != "win32", strict=True, reason="M3: see bugs_para_corrigir.md")
def test_uses_a_native_cli(cli):
    upload()
    assert cli.executable.endswith(".exe") is (sys.platform == "win32")


def test_upload_finds_the_bundled_files(cli, monkeypatch):
    """Worker must resolve bundled files via files('pydaq') for Python 3.9 compatibility (B39)."""
    called_with = []

    def spy_files(package):
        called_with.append(package)
        return importlib.resources.files(package)

    monkeypatch.setattr(firmware, "files", spy_files, raising=False)
    _, (ok, message) = upload()
    assert ok, message
    assert called_with and all(pkg == "pydaq" for pkg in called_with)


def test_firmware_sets_short_serial_timeout_and_warmup_ends_with_newline(arduino, clock):
    """arduino_code.ino must call Serial.setTimeout and Python warm-ups must send b'0\\n' (B41)."""
    from fakes import Plant
    from pydaq.step_response import StepResponse
    from pydaq.get_model import GetModel

    arduino.plant = Plant(0.8, 0.2, inputs=(9,), delay=1)

    sketch = (importlib.resources.files("pydaq") / "arduino_code" / "arduino_code.ino").read_text(encoding="utf-8")
    assert "Serial.setTimeout(" in sketch

    raw_writes = []
    orig_write = arduino.write

    def spy_write(data):
        raw_writes.append(data)
        return orig_write(data)

    arduino.write = spy_write
    sr = StepResponse(com="COM1", ts=0.1, session_duration=0.1, save=False, plot_mode="no")
    sr.step_response_arduino()
    assert b"0\n" in raw_writes and b"0" not in raw_writes

    raw_writes.clear()
    gm = GetModel(
        com="COM1", ts=0.1, session_duration=2.0, start_save_time=0,
        save=False, plot_mode="no", degree=1, out_lag=1, inp_lag=1,
    )
    gm.get_model_arduino()
    assert b"0\n" in raw_writes and b"0" not in raw_writes


def test_firmware_protects_uart_pins_and_clamps_pwm(arduino, clock):
    """Firmware must skip D0/D1, validate pin in [2..13], constrain PWM [0..255], and Python must clamp duty (B40, B42)."""
    from fakes import Plant
    from pydaq.step_response import StepResponse
    from pydaq.get_model import GetModel

    sketch = (importlib.resources.files("pydaq") / "arduino_code" / "arduino_code.ino").read_text(encoding="utf-8")
    assert "for (int i = 2; i <= 13; i++)" in sketch or "for(int i = 2; i <= 13; i++)" in sketch
    assert "pin >= 2 && pin <= 13" in sketch
    assert "constrain(val, 0, 255)" in sketch

    arduino.plant = Plant(0.8, 0.2, inputs=(9,), delay=1)
    arduino.sent.clear()
    sr = StepResponse(
        com="COM1", ts=0.1, session_duration=0.2, step_time=0.1,
        step_min=-2.0, step_max=8.0, save=False, plot_mode="no",
    )
    sr.step_response_arduino()
    duties = [int(m.split(":")[1]) for m in arduino.sent if ":" in m]
    assert duties and all(0 <= d <= 255 for d in duties) and 0 in duties and 255 in duties

    arduino.sent.clear()
    gm = GetModel(
        com="COM1", ts=0.1, session_duration=2.0, start_save_time=0,
        ao_min=-2.0, ao_max=8.0, save=False, plot_mode="no", degree=1, out_lag=1, inp_lag=1,
    )
    gm.get_model_arduino()
    duties_gm = [int(m.split(":")[1]) for m in arduino.sent if ":" in m]
    assert duties_gm and all(0 <= d <= 255 for d in duties_gm) and 0 in duties_gm and 255 in duties_gm
