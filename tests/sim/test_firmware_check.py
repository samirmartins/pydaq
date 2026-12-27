import importlib.resources
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from pydaq.guis import firmware_arduino_widget as firmware
from pydaq.utils.arduino_protocol import HANDSHAKE_REPLY, OUTPUT_QUEUE_SIZE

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
    install = [] if installed else ["config", "core update-index", "core install"]
    assert names == ["core list", *install, "compile", "upload"]
    assert cli.calls[-1][:5] == ["upload", "-p", "COM3", "--fqbn", "arduino:avr:nano"]
    assert cli.calls[-1][5].endswith("arduino_code.ino")


@pytest.mark.parametrize(
    "step, message",
    [
        ("core install", "Core installation"),
        ("compile", "Compilation"),
        ("upload", "Upload failed"),
    ],
)
def test_failed_step(cli, step, message):
    cli.fail = step
    _, (ok, text) = upload()
    assert not ok and text.startswith(message) and "boom" in text


def test_blocked_port(cli):
    cli.fail, cli.stderr = "upload", b"can't open device: Access is denied"
    assert "is blocked" in upload()[1][1]


def test_linux_permission_denied_suggests_dialout(cli):
    cli.fail, cli.stderr = "upload", b"can't open device /dev/ttyACM0: Permission denied"
    ok, message = upload()[1]
    assert not ok and "dialout" in message


def test_unexpected_error(monkeypatch):
    def crash(*args, **kwargs):
        raise OSError("no exec")

    monkeypatch.setattr(subprocess, "run", crash)
    assert upload()[1] == (False, "Unexpected worker error: no exec")


@pytest.mark.parametrize(
    "present, message", [([], "arduino-cli"), (["tools/arduino-cli"], "sketch not found")]
)
def test_missing_files(monkeypatch, tmp_path, present, message):
    cli_name = "arduino-cli.exe" if sys.platform == "win32" else "arduino-cli"
    for name in present:
        p = tmp_path / ("tools/" + cli_name if name.endswith("arduino-cli") else name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("")
    monkeypatch.setattr(firmware, "files", lambda package: tmp_path)
    monkeypatch.setattr(firmware, "_get_cache_tools_dir", lambda: tmp_path / "empty_cache")
    if not present:  # not installed on the system and offline
        monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
        monkeypatch.setattr(
            firmware,
            "_download_arduino_cli",
            lambda *a, **k: (_ for _ in ()).throw(OSError("offline")),
        )
    _, (ok, text) = upload()
    assert not ok and message in text


def test_on_demand_download_extracts_cli_and_reuses_cache(cli, monkeypatch, tmp_path):
    """When arduino-cli is not bundled or in PATH, worker downloads it to cache and reuses it."""
    import io
    import tarfile
    import zipfile

    cache_dir = tmp_path / "cache"
    cli_name = "arduino-cli.exe" if sys.platform == "win32" else "arduino-cli"
    buf = io.BytesIO()
    if sys.platform == "win32":
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(cli_name, b"fake-cli-binary")
    else:
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            info = tarfile.TarInfo(name=cli_name)
            data = b"fake-cli-binary"
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    archive_bytes = buf.getvalue()

    downloads = []

    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    monkeypatch.setattr(firmware, "_get_cache_tools_dir", lambda: cache_dir)
    monkeypatch.setattr(
        firmware.urllib.request,
        "urlopen",
        lambda url, timeout=60: (downloads.append(url), FakeResp(archive_bytes))[1],
    )

    _, (ok1, msg1) = upload()
    assert ok1, msg1
    assert len(downloads) == 1
    assert (cache_dir / cli_name).is_file()

    # Second upload reuses cached binary without downloading again
    _, (ok2, msg2) = upload()
    assert ok2, msg2
    assert len(downloads) == 1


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


def test_upload_falls_back_to_package_dir_when_files_resolves_namespace(cli, monkeypatch, tmp_path):
    """If importlib.resources.files('pydaq') resolves the outer repo root, resolve nested pydaq/."""
    fake_repo_root = tmp_path / "pydaq"
    nested_sketch = fake_repo_root / "pydaq" / "arduino_code" / "arduino_code.ino"
    nested_sketch.parent.mkdir(parents=True)
    nested_sketch.write_text("// sketch")
    monkeypatch.setattr(firmware, "files", lambda _pkg: fake_repo_root, raising=False)
    _, (ok, message) = upload()
    assert ok, message
    assert cli.calls[-1][-1] == str(nested_sketch)


def test_firmware_sets_short_serial_timeout_and_warmup_ends_with_newline(arduino, clock):
    """arduino_code.ino must call Serial.setTimeout and Python warm-ups must send b'0\\n' (B41)."""
    from fakes import Plant

    from pydaq.guis.data_driven_control_window_dialog import ExperimentWorker
    from pydaq.lqr_control import LQRControl
    from pydaq.open_loop_experiment import OpenLoopExperiment
    from pydaq.system_identification import SystemIdentification

    arduino.plant = Plant(0.8, 0.2, inputs=(9,), delay=1)

    sketch = (importlib.resources.files("pydaq") / "arduino_code" / "arduino_code.ino").read_text(
        encoding="utf-8"
    )
    assert "Serial.setTimeout(" in sketch

    raw_writes = []
    orig_write = arduino.write

    def spy_write(data):
        raw_writes.append(data)
        return orig_write(data)

    arduino.write = spy_write
    sr = OpenLoopExperiment(com="COM1", ts=0.1, session_duration=0.1, save=False, plot_mode="no")
    sr.open_loop_experiment_arduino()
    assert b"0\n" in raw_writes and b"0" not in raw_writes

    raw_writes.clear()
    gm = SystemIdentification(
        com="COM1",
        ts=0.1,
        session_duration=2.0,
        start_save_time=0,
        save=False,
        plot_mode="no",
        degree=1,
        out_lag=1,
        inp_lag=1,
    )
    gm.system_identification_arduino()
    assert b"0\n" in raw_writes and b"0" not in raw_writes

    raw_writes.clear()
    lqr = LQRControl(com="COM1", ts=0.1, session_duration=0.1, save=False, plot_mode="no")
    lqr.A = lqr.B = lqr.Q = lqr.R = [[1.0]]
    lqr.lqr_control_arduino()
    assert b"0\n" in raw_writes and b"0" not in raw_writes

    raw_writes.clear()
    ExperimentWorker(
        {"simulate": False, "port": "COM1", "baud": 115200, "Ts": 0.1, "setpoint": 0.0}
    )._open()
    assert raw_writes == [b"0\n", b"V\n"]


def test_firmware_protects_uart_pins_and_clamps_pwm(arduino, clock):
    """Firmware must skip D0/D1, validate pin in [2..last pin of the board], constrain PWM [0..255], and Python must clamp duty (B40, B42)."""
    from fakes import Plant

    from pydaq.open_loop_experiment import OpenLoopExperiment
    from pydaq.system_identification import SystemIdentification

    sketch = (importlib.resources.files("pydaq") / "arduino_code" / "arduino_code.ino").read_text(
        encoding="utf-8"
    )
    assert "for (int i = 2; i <= 13; i++)" in sketch or "for(int i = 2; i <= 13; i++)" in sketch
    assert "pin >= 2 && pin < NUM_DIGITAL_PINS" in sketch
    assert "constrain(val, 0, 255)" in sketch

    arduino.plant = Plant(0.8, 0.2, inputs=(9,), delay=1)
    arduino.sent.clear()
    sr = OpenLoopExperiment(
        com="COM1",
        ts=0.1,
        session_duration=0.2,
        step_time=0.1,
        step_min=-2.0,
        step_max=8.0,
        save=False,
        plot_mode="no",
    )
    sr.open_loop_experiment_arduino()
    duties = [int(m.split(":")[-1]) for m in arduino.sent if m.startswith("Q:")]
    assert duties and all(0 <= d <= 255 for d in duties) and 0 in duties and 255 in duties

    arduino.sent.clear()
    gm = SystemIdentification(
        com="COM1",
        ts=0.1,
        session_duration=2.0,
        start_save_time=0,
        ao_min=-2.0,
        ao_max=8.0,
        save=False,
        plot_mode="no",
        degree=1,
        out_lag=1,
        inp_lag=1,
    )
    gm.system_identification_arduino()
    duties_gm = [int(m.split(":")[-1]) for m in arduino.sent if m.startswith("Q:")]
    assert (
        duties_gm and all(0 <= d <= 255 for d in duties_gm) and 0 in duties_gm and 255 in duties_gm
    )


def test_firmware_v2_spec_no_string_500k_baud_prescaler_64_and_micros_timing():
    """Firmware v2 must run at 500000 baud, use ADC prescaler 64, avoid String, and preserve PWM timers."""
    sketch = (importlib.resources.files("pydaq") / "arduino_code" / "arduino_code.ino").read_text(
        encoding="utf-8"
    )
    assert "Serial.begin(500000)" in sketch
    assert f'F("{HANDSHAKE_REPLY.decode()}")' in sketch
    assert f"OUTPUT_QUEUE_SIZE = {OUTPUT_QUEUE_SIZE};" in sketch
    assert "ADCSRA" in sketch
    assert "0x06" in sketch  # prescaler 64
    assert "micros()" in sketch
    assert "0xAA" in sketch and "0x55" in sketch
    # Zero dynamic String allocations anywhere in non-comment code
    code_lines = [
        line.split("//", 1)[0]
        for line in sketch.splitlines()
        if not line.strip().startswith("*") and not line.strip().startswith("/*")
    ]
    assert all("String " not in line and "String(" not in line for line in code_lines)


def test_fake_arduino_v2_binary_streaming_and_poll(arduino):
    """FakeArduino v2 must support V handshake, S binary streaming, W actuation, and P round-trip."""
    from fakes import constant

    from pydaq.utils.arduino_protocol import (
        BinaryFrameParser,
        encode_actuate,
        encode_poll,
        encode_start_stream,
        encode_stop,
        verify_firmware_v2,
    )

    arduino.plant = constant(ch0=2.5, ch2=4.0)
    arduino.open()

    assert verify_firmware_v2(arduino) is True

    # Streaming mode
    arduino.write(encode_start_stream(500, [0, 2]))
    raw = arduino.read(30)
    parser = BinaryFrameParser()
    frames = parser.feed(raw)
    assert len(frames) >= 1
    _seq, volts = frames[0]
    assert volts[0] == pytest.approx(2.5, abs=0.02)
    assert volts[2] == pytest.approx(4.0, abs=0.02)

    # Actuate without stopping stream
    arduino.write(encode_actuate({9: 128}))
    assert arduino.duty[9] == 128

    # Stop stream
    arduino.write(encode_stop())
    assert arduino.duty == {}

    # Closed-loop poll
    parser.reset()
    arduino.write(encode_poll([0, 2], {9: 200}))
    assert arduino.duty[9] == 200
    poll_frames = parser.feed(arduino.read(arduino.in_waiting or 20))
    assert len(poll_frames) == 1
    assert poll_frames[0][1][0] == pytest.approx(2.5, abs=0.02)
    assert poll_frames[0][1][2] == pytest.approx(4.0, abs=0.02)


def test_fake_task_hardware_timed_chunks_and_usb6008_fallback(nidaq):
    """FakeTask must support hardware-timed chunked reads and simulate USB-6008 AO error."""
    import nidaqmx
    from fakes import constant
    from nidaqmx.constants import AcquisitionType
    from nidaqmx.errors import DaqError

    nidaq.plant = constant(ch0=1.5, ch1=3.0)

    with nidaqmx.Task() as task:
        task.ai_channels.add_ai_voltage_chan("Dev1/ai0,Dev1/ai1")
        task.timing.cfg_samp_clk_timing(
            rate=10000.0, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=2000
        )
        task.start()
        chunk = task.read(number_of_samples_per_channel=10)
        assert len(chunk) == 2
        assert len(chunk[0]) == 10
        assert chunk[0][0] == pytest.approx(1.5)
        assert chunk[1][0] == pytest.approx(3.0)
        task.stop()

    # Simulate NI USB-6008 (AO does not support hardware-timed clock)
    nidaq.ao_hw_timed = False
    with nidaqmx.Task() as ao_task:
        ao_task.ao_channels.add_ao_voltage_chan("Dev1/ao0")
        with pytest.raises(DaqError):
            ao_task.timing.cfg_samp_clk_timing(
                rate=1000.0, sample_mode=AcquisitionType.FINITE, samps_per_chan=100
            )


def _sketch():
    return (importlib.resources.files("pydaq") / "arduino_code" / "arduino_code.ino").read_text(
        encoding="utf-8"
    )


def test_firmware_counts_the_samples_it_had_to_skip():
    """Otherwise a board that cannot follow the rate would look perfect and time.dat would be compressed."""
    loop = _sketch().split("void loop()")[1]
    assert "seq += skipped" in loop


def test_firmware_accepts_a_command_for_twelve_pins():
    longest = "P:63,4294967295|" + ",".join(f"{pin}:255" for pin in range(42, 54))
    size = int(re.search(r"CMD_BUF_SIZE = (\d+)", _sketch()).group(1))
    assert len(longest) < size <= 255  # the length is kept in a uint8_t


def test_old_board_cannot_supply_measurement_time(arduino):
    from pydaq.utils.arduino_protocol import negotiate_timing, verify_firmware_v2

    arduino.timing_supported = False
    assert verify_firmware_v2(arduino)
    with pytest.raises(RuntimeError, match="PYDAQ3"):
        negotiate_timing(arduino, [0])
    assert not any(m.startswith("S:") for m in arduino.sent)


def test_timing_reply_identifies_the_supported_avr_targets():
    sketch = (importlib.resources.files("pydaq") / "arduino_code" / "arduino_code.ino").read_text()
    for board in ["UNO", "NANO", "MEGA2560", "MEGA1280", "LEONARDO"]:
        assert f'F(",{board}")' in sketch


def test_firmware_reads_any_input_and_drives_any_pin_of_its_board():
    sketch = _sketch()
    assert (
        "Serial.print(NUM_ANALOG_INPUTS)" in sketch and "Serial.println(NUM_DIGITAL_PINS)" in sketch
    )
    assert "cmd[0] == 'A' && cmd[1] == ':'" in sketch
    assert "analogRead(A0 + analogInputs[ch])" in sketch and "ANALOG_PINS" not in sketch
    assert "pin >= 2 && pin < NUM_DIGITAL_PINS" in sketch
