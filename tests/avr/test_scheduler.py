"""Exercise the shipped sketch against a deterministic serial peer, without a USB port."""

import ctypes
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def firmware(tmp_path_factory):
    return build_sketch(tmp_path_factory)


def build_sketch(tmp_path_factory, *flags):
    if not shutil.which("g++"):
        pytest.skip("native sketch tests require g++")
    root = Path(__file__).resolve().parents[2]
    # Windows ctypes does not search the MinGW bin directory for runtime DLLs.
    windows = sys.platform == "win32"
    target = tmp_path_factory.mktemp("avr") / ("board.dll" if windows else "board.so")
    source = target.with_suffix(".cpp")
    source.write_text(
        '#include "arduino_code.ino"\nextern "C" int mux(int i) {return muxList[i];}\n'
    )
    subprocess.run(
        [
            "g++",
            *flags,
            "-shared",
            "-static" if windows else "-fPIC",
            "-x",
            "c++",
            "-I",
            str(root / "tests/avr"),
            "-I",
            str(root / "pydaq/arduino_code"),
            str(source),
            "-o",
            str(target),
        ],
        check=True,
    )
    return ctypes.CDLL(str(target))


class Port:
    tick_us = 1.0  # Native adapter advances by exact microseconds.
    baudrate = 500000

    def flush(self):
        pass

    timeout = 0.1
    is_open = True

    def __init__(self, firmware):
        self.firmware = firmware
        self.rx = b""
        self.write(b"0\n")

    def write(self, command, dt=0):
        buf = ctypes.create_string_buffer(4096)
        size = self.firmware.step(dt, command, buf, len(command))
        self.rx += buf.raw[:size]
        return len(command)

    def read(self, n):
        result, self.rx = self.rx[:n], self.rx[n:]
        return result

    def readline(self):
        return self.read(len(self.rx))

    def reset_input_buffer(self):
        self.rx = b""


def test_extension(firmware):
    port = Port(firmware)
    port.write(b"H\n")
    assert port.readline() == b"PYDAQ3-S1\n"


def test_queue_faults_and_stop(firmware):
    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.arduino_schedule import confirm, packet

    port = Port(firmware)
    for failure in ("overflow", "underrun", "stop", "CRC"):
        s = negotiate_timing(port, [0]).session
        port.write(packet("G", s, 0, "000003E808000000065"))
        block = packet("B", s, 0, "080" * 32)
        if failure == "CRC":
            port.write(block.replace(b"080", b"081"))
            with pytest.raises(RuntimeError, match="invalid"):
                confirm(port, s, 0)
        elif failure == "overflow":
            port.write(block)
            port.write(packet("B", s, 32, "080" * 32))
            port.write(packet("B", s, 64, "080"))
            with pytest.raises(RuntimeError, match="overflow"):
                confirm(port, s, 0)
        else:
            port.write(packet("B", s, 0, "080" * (2 if failure == "stop" else 1)))
            port.write(packet("R", s, 0))
            confirm(port, s, 0)
            assert firmware.pin(9) == 255
            if failure == "stop":
                port.write(b"0\n", 1000)
                assert not port.rx
            else:
                port.write(b"", 1000)
                with pytest.raises(RuntimeError, match="underrun"):
                    confirm(port, s, 1)
        assert firmware.pin(9) == 0


@pytest.mark.parametrize("fault", ["late", "stale", "duplicate", "disconnect"])
def test_feedback_watchdog(firmware, fault):
    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.arduino_schedule import confirm, packet

    port = Port(firmware)
    parser = negotiate_timing(port, [1, 0])
    s = parser.session
    port.write(packet("C", s, 0, "0000271003"))
    assert parser.feed(port.read(parser.size))[0].times == (56, 0)
    cmd = packet("A", s, 0, "9FF")
    port.write(cmd)
    confirm(port, s, 0)
    assert firmware.pin(9) == 255
    if fault == "duplicate":
        port.write(cmd)
    else:
        port.write(b"", 9888)
        assert parser.feed(port.read(parser.size))[0].applied == 0
        if fault == "disconnect":
            port.write(b"", 10000)
        elif fault == "late":
            port.write(packet("A", s, 1, "901"), 10000)
        else:
            port.write(cmd)
    with pytest.raises(RuntimeError, match="deadline|invalid"):
        confirm(port, s, 1)
    assert firmware.pin(9) == 0


def test_generation_refill_and_rollover(firmware):
    from types import SimpleNamespace

    import numpy as np

    from pydaq.utils.arduino_schedule import generate

    class TickPort(Port):
        def read(self, n):
            if not self.rx:
                self.write(b"", 10000)
            return super().read(n)

    port = TickPort(firmware)
    port.pydaq4 = True
    port.write(b"", (0xFFFFF000 - firmware.now()) & 0xFFFFFFFF)
    rows = []
    data = np.tile([[2.5, 5], [3, 0]], (101, 1))
    buffer = SimpleNamespace(append_sample=lambda t, values: rows.append((t, values)))
    assert generate(port, ["D13", "D2"], data, 0.01, buffer, lambda: False) is True
    np.testing.assert_allclose([t for t, _ in rows], np.arange(len(data)) * 0.01)
    assert [list(v.values()) for _, v in rows] == [[0, 5], [5, 0]] * 101
    assert firmware.pin(13) == firmware.pin(2) == 0
    assert port.baudrate == 500000


def test_control_cycles_and_pause(firmware):
    from pydaq.utils.arduino_protocol import negotiate_timing, poll
    from pydaq.utils.arduino_schedule import actuate, enable, suspend
    from pydaq.utils.streaming import BoardTime

    port = Port(firmware)
    parser = negotiate_timing(port, [1, 0])
    clock = BoardTime(parser, ["A1", "A0"], 0.01)
    enable(port, clock)
    for i in range(3):
        if i == 2:
            suspend(port, clock)
            port.write(b"", 30000)
        elif i:
            port.write(b"", 9888)
        _, frames = poll(port, parser, b"P:3\n")
        clock.extend(frames)
        actuate(port, clock, "W:9:123,10:67\n")
        assert firmware.pin(9) == 123 and firmware.pin(10) == 67
    assert clock.events == [(0, 112), (1, 10112), (2, 40280)]
    assert list(clock.ticks["A1"]) == [56, 10056, 40224]


def test_staged_excitation(firmware):
    from pydaq.utils.arduino_protocol import negotiate_timing, poll
    from pydaq.utils.arduino_schedule import enable
    from pydaq.utils.streaming import BoardTime

    class TickPort(Port):
        def read(self, n):
            if not self.rx:
                self.write(b"", 9944)
            return super().read(n)

    port = TickPort(firmware)
    parser = negotiate_timing(port, [0])
    clock = BoardTime(parser, ["A0"], 0.01)
    enable(port, clock)
    for i in range(3):
        _, frames = poll(port, parser, f"P:1|9:{i}\n".encode())
        assert firmware.pin(9) == i
        clock.extend(frames)
    assert clock.events == [(0, 0), (1, 10000), (2, 20000)]


def test_periodic_benchmark_exercises_firmware(firmware):
    from threading import Event

    from pydaq.utils.benchmark_boards import _scheduled_trial

    class TickPort(Port):
        def read(self, n):
            if not self.rx:
                self.write(b"", 9944)
            return super().read(n)

    mode, times = _scheduled_trial(TickPort(firmware), [0], 9, 0.01, 0.1, Event())
    assert "Arduino" in mode and times == pytest.approx([i / 100 for i in range(10)])
    assert firmware.pin(9) == 0


def test_long_control_keeps_session_objects_out_of_full_collections(firmware, monkeypatch):
    # After 773 s at 170 Hz the objects kept by the session made a full collection last 11.5 ms.
    import gc
    from threading import Event

    from pydaq.utils.benchmark_boards import _scheduled_trial

    class TickPort(Port):
        def read(self, n):
            if not self.rx:
                self.write(b"", 9944)
            return super().read(n)

    freezes = []
    freeze = gc.freeze
    monkeypatch.setattr(gc, "freeze", lambda: (freezes.append(1), freeze()))
    try:
        _, times = _scheduled_trial(TickPort(firmware), [0], 9, 0.01, 6.0, Event())
    finally:
        gc.unfreeze()
    assert len(times) == 600
    assert len(freezes) >= 1 + 600 // 256


def test_malformed_line_cannot_reactivate_pin(firmware):
    port = Port(firmware)
    port.write(b"!" * 128 + b"9:255\n")
    assert firmware.pin(9) == 0


def test_lqr_saved_values_match_adc_and_action_clocks(firmware, tmp_path):
    import numpy as np

    from pydaq.lqr_control import LQRControl

    class LoopPort(Port):
        reset_output_buffer = Port.reset_input_buffer

        def read(self, n):
            if not self.rx:
                self.write(b"", 9888)
            return super().read(n)

        def close(self):
            self.is_open = False

    obj = LQRControl(ts=0.01, session_duration=0.2, plot_mode="no", save=True)
    obj.path = str(tmp_path)
    obj._open_serial = lambda: setattr(obj, "ser", LoopPort(firmware))
    obj.channels, obj.ao_channels = ["A1", "A0"], ["D9", "D10"]
    obj.A, obj.B, obj.Q, obj.R = (np.eye(2) * k for k in (0.9, 0.5, 1.0, 1.0))
    obj.use_reference = True
    obj.x_ref, obj.u_eq = [5.0, 5.0], [1.0, 2.0]
    obj.lqr_control_arduino()
    from pathlib import Path

    folder = Path(obj.path)

    def load(name):
        return np.loadtxt(folder / (name + ".dat"))

    t = np.arange(21) / 100
    np.testing.assert_allclose(load("time"), t)
    np.testing.assert_allclose(load("states_time"), np.column_stack([t + 0.000056, t]))
    np.testing.assert_allclose(load("control_time"), t + 0.000112)
    import json

    info = json.loads((folder / "timing.json").read_text())
    assert info["protocol"] == "PYDAQ4" and info["baud"] == 2000000
    x = np.tile([5.0 * 1022 / 1023, 5.0], (21, 1))
    np.testing.assert_allclose(load("states"), x, atol=1e-6)
    np.testing.assert_allclose(load("control"), (5.0 - x) @ obj.K.T + [1.0, 2.0], atol=1e-6)


@pytest.mark.parametrize("sample_count", [1, 2])
def test_long_output_wait_honors_stop(firmware, sample_count):
    from types import SimpleNamespace

    import numpy as np

    from pydaq.utils.arduino_schedule import generate

    class DelayedPort(Port):
        stopped = False

        def read(self, n):
            if not self.rx:
                self.stopped = True
                assert self.timeout <= 0.05
            return super().read(n)

    port = DelayedPort(firmware)
    rows = []
    buffer = SimpleNamespace(append_sample=lambda *args: rows.append(args))
    completed = generate(
        port, ["D9"], np.full(sample_count, 5.0), 10.0, buffer, lambda: port.stopped
    )
    assert len(rows) == 1  # With one sample, only the final confirmation is pending.
    assert completed is False
    assert firmware.pin(9) == 0


def test_hardware_blocks_from_sketch(firmware):
    from pydaq.utils.arduino_blocks import BlockParser
    from pydaq.utils.arduino_schedule import packet

    port = Port(firmware)
    port.write(b"V\n")
    assert b"PYDAQ4" in port.readline()
    port.write(b"T:42\n")
    port.readline()
    # 80 us per scan, A0/A2, divide by 16, two scans per block.
    port.write(packet("F", 42, 0, "0050050402"))
    parser = BlockParser(42, [2, 0], 80)
    for _ in range(2):
        for code in [1023, 0, 512, 100]:
            firmware.conversion(40, code)
        port.write(b"")
        frames = parser.feed(port.readline())
        assert len(frames) == 2 and frames[0].values == {0: 5.0, 2: 0.0}
    assert frames[-1].times == (280, 240)
    # Stall the consumer until the ring is exhausted.
    for _ in range(64):
        firmware.conversion(40, 10)
    port.write(b"")
    with pytest.raises(RuntimeError, match="overflow"):
        parser.feed(port.readline())
    port.write(b"0\n")
    assert not port.readline()


def test_negotiated_speed_reverts_on_missing_confirmation(firmware):
    from pydaq.utils.arduino_schedule import confirm, packet

    port = Port(firmware)
    port.write(b"T:51\n")
    port.readline()
    port.write(packet("U", 51, 2000000))
    assert firmware.linkSpeed() == 2000000
    port.write(b"", 600000)
    assert firmware.linkSpeed() == 500000
    port.write(packet("U", 51, 1000000))
    port.write(packet("E", 51, 42))
    confirm(port, 51, 42)
    port.write(b"", 600000)
    assert firmware.linkSpeed() == 1000000
    port.write(b"0\n")
    assert firmware.linkSpeed() == 500000


class ContinuousPort(Port):
    """Drive the compiled ADC ISR adapter at the programmed conversion cadence."""

    baudrate = 500000
    words = 0
    port = "native"

    def flush(self):
        pass

    def reset_output_buffer(self):
        pass

    def close(self):
        self.is_open = False

    def write(self, command, dt=0):
        if command.startswith((b"!F", b"!X")):
            mask = int(command[22:24], 16)
            self.channels = [c for c in range(6) if mask & 1 << c]
            self.dt = int(command[18:22], 16) // len(self.channels)
            self.words = int(command[26:28], 16) * len(self.channels)
        elif command == b"0\n":
            self.words = 0
        return super().write(command, dt)

    def read(self, n):
        if self.words and not self.rx:
            for i in range(self.words):
                self.firmware.conversion(self.dt, 1023 - self.channels[i % len(self.channels)])
            self.write(b"")
        return super().read(n)


@pytest.mark.parametrize("profile, period", [("precision", 240), ("performance", 40)])
def test_continuous_export_uses_each_trigger_and_stops(firmware, tmp_path, profile, period):
    import json

    import numpy as np

    from pydaq.data_acquisition import DataAcquisition

    port = ContinuousPort(firmware)
    obj = DataAcquisition(
        device="Arduino",
        channels=["A2", "A0"],
        ts=period / 1e6,
        session_duration=100 * period / 1e6,
        adc_profile=profile,
    )
    obj.path = str(tmp_path)
    obj._open_serial = lambda: setattr(obj, "ser", port)
    obj.data_acquisition_arduino()
    from pathlib import Path

    folder = Path(obj.path)
    assert not port.is_open and firmware.linkSpeed() == 500000
    t = np.loadtxt(folder / "time.dat")
    np.testing.assert_allclose(t[:, 1], np.arange(101) * period / 1e6)
    np.testing.assert_allclose(t[:, 0] - t[:, 1], period / 2e6)
    assert np.allclose(np.loadtxt(folder / "data.dat"), [5 * 1021 / 1023, 5])
    info = json.loads((folder / "timing.json").read_text())
    assert info["valid"] and info["protocol"] == "PYDAQ4" and info["adc_profile"] == profile


def test_compact_feedback_duty_bytes_are_not_serial_commands(firmware):
    from pydaq.utils.arduino_protocol import negotiate_timing, poll, verify_firmware_v2
    from pydaq.utils.arduino_schedule import actuate, enable
    from pydaq.utils.streaming import BoardTime

    port = ContinuousPort(firmware)
    assert verify_firmware_v2(port)
    parser = negotiate_timing(port, [0])
    clock = BoardTime(parser, ["A0"], 0.001)
    enable(port, clock, ["D9", "D10"])
    assert firmware.linkSpeed() == 2000000
    for index, duty in enumerate((10, 13, 0, 255)):
        if index:
            port.write(b"", 944)
        _, frames = poll(port, parser, b"P:1\n")
        clock.extend(frames)
        actuate(port, clock, f"W:9:{duty},10:13\n")
        assert firmware.pin(9) == duty and firmware.pin(10) == 13
    assert clock.events[-1] == (3, 3056)
    port.write(b"0\n")
    assert firmware.pin(9) == 0 and firmware.linkSpeed() == 500000


@pytest.mark.parametrize("period_us, late", [(10000, False), (1000, False), (1000, True)])
def test_ddc_collection_actuates_after_the_firmware_scan(firmware, period_us, late):
    import numpy as np

    from pydaq.guis.data_driven_control_window_dialog import ExperimentWorker
    from pydaq.utils.arduino_protocol import verify_firmware_v2
    from pydaq.utils.arduino_schedule import DeadlineMissed

    class CollectionPort(ContinuousPort):
        def read(self, n):
            if not self.rx:
                self.write(b"", period_us - 56)
            return super().read(n)

        def write(self, command, dt=0):
            delay = period_us if late and command.startswith(b"\xfe") else dt
            return super().write(command, delay)

    port = CollectionPort(firmware)
    worker = ExperimentWorker(
        dict(
            simulate=False,
            port="native",
            baud=500000,
            ai_index=0,
            pwm_pin=9,
            adc_min=0.0,
            adc_max=5.0,
            safe=0.0,
            u_min=0.0,
            u_max=5.0,
            Ts=period_us / 1e6,
            cycles=10,
            prbs_bits=6,
            prbs_seed=3,
            var_tb=1,
            v_min=0.5,
            v_max=4.5,
            setpoint=2.0,
        )
    )
    worker.ser = port
    assert verify_firmware_v2(port)
    try:
        if late:
            with pytest.raises(DeadlineMissed, match="deadline"):
                worker._collect()
            assert worker.prbs_buffer.count == 0 and firmware.pin(9) == 0
        else:
            worker._collect()
            times, _ = worker.prbs_buffer.snapshot()
            clock = worker.clocks["collection"]
            indices, writes = np.asarray(clock.events).T
            np.testing.assert_array_equal(indices, np.arange(10))
            np.testing.assert_allclose(np.diff(times), worker.cfg["Ts"])
            np.testing.assert_allclose(writes - times * 1e6, 56)
            assert clock.valid
    finally:
        worker._send_only(0.0)


def test_both_adc_profiles_report_measured_rates_and_limits(firmware, monkeypatch):
    import time
    from threading import Event

    from pydaq.utils.arduino_benchmark import acquisition
    from pydaq.utils.arduino_protocol import verify_firmware_v2

    port = ContinuousPort(firmware)
    assert verify_firmware_v2(port)
    elapsed = [0.0]

    def read(n):
        if port.words and not port.rx:
            elapsed[0] += port.words * port.dt * 1e-6
        return ContinuousPort.read(port, n)

    monkeypatch.setattr(port, "read", read)
    monkeypatch.setattr(time, "perf_counter", lambda: elapsed[0])
    monkeypatch.setattr(time, "sleep", lambda _: None)
    profiles = acquisition(port, [0], Event(), lambda _: None, 0.03)
    assert [p.name for p in profiles] == ["precision", "performance"]
    assert profiles[0].peak_hz >= 9000
    assert profiles[1].peak_hz > 50000
    assert all(0 < p.recommended_hz < p.peak_hz for p in profiles)
    assert all(p.stream.checks[-1].ok for p in profiles)


def test_pydaq4_benchmark_reports_both_profiles_and_feedback(firmware, monkeypatch, qtbot):
    from threading import Event
    from types import SimpleNamespace

    from pydaq.guis.benchmarking_widget import report_text
    from pydaq.utils.benchmark_boards import benchmark_arduino

    elapsed = [0.0]
    monkeypatch.setattr(
        "pydaq.utils.arduino_benchmark.time",
        SimpleNamespace(perf_counter=lambda: elapsed[0], sleep=lambda _: None),
    )

    class BenchPort(ContinuousPort):
        def write(self, command, dt=0):
            if command.startswith(b"!C"):
                self.period = int(command[18:26], 16)
            return super().write(command, dt)

        def read(self, n):
            if self.words and not self.rx:
                elapsed[0] += self.words * self.dt / 1e6
            elif not self.rx and hasattr(self, "period"):
                self.write(b"", self.period - 56)
            return super().read(n)

    port = BenchPort(firmware)
    monkeypatch.setattr("serial.Serial", lambda *a, **k: port)
    result = benchmark_arduino("native", 1, Event(), lambda _: None, 0.03, 0.02, 0.02)
    from pydaq.guis.benchmarking_widget import BenchmarkingWidget, format_period

    window = BenchmarkingWidget()
    qtbot.addWidget(window)
    window._show_result(result)
    assert (
        format_period(1 / result.profiles[0].recommended_hz) in window.acquisition_card.value.text()
    )
    assert len(result.step_profiles) == len(result.identification_profiles) == 2
    assert all(p.recommended_hz for p in (*result.step_profiles, *result.identification_profiles))
    for label in ("Open-Loop (Step)", "System Identification", "Performance"):
        assert label in window.acquisition_card.value.text() and label in report_text(result)
    assert format_period(result.control.recommended_s) in window.control_card.value.text()
    assert "short trial" not in window.control_card.detail.text()
    assert (
        "recommended" in window.control_card.detail.text()
        and "peak" in window.control_card.detail.text()
    )
    report = report_text(result)
    lines = report.splitlines()
    assert (
        len(lines) <= 25
        and lines[0].startswith("PYDAQ Benchmark · ")
        and "D9 held at 0 V" in lines[0]
    )
    assert lines[1] == "Board clock 0.00% slow, corrected in saved times · link 2 Mbaud"
    assert "outside the usual oscillator tolerance" not in report
    for profile in result.profiles:
        row = next(line for line in lines if line.strip().startswith(profile.name.capitalize()))
        assert format_period(1 / profile.recommended_hz) in row
    assert "each rate confirmed 3 × 30 ms" in report
    assert "A0 at the 5 V rail: ADC noise not measured" in report and "ADC noise (SD)" not in report
    assert "Use Precision unless you need more than" in report
    assert (
        "PID + LQR + Data-Driven running together" in report and "ADC to output p99 56 µs" in report
    )
    assert result.control.ts and result.control.recommended_s > result.control.ts
    assert "spare per cycle" in report and "USB round trip" in report
    assert sum(line.strip().startswith("Limited by") for line in lines) == 1
    assert "Short trials without plots or filters." in report and "corrupted" not in report
    for gone in (
        "Aggregate",
        "Block clock error",
        "Recommended trial",
        "Round trip:",
        "Shortest Ts",
    ):
        assert gone not in report

    # A slow oscillator and corrupted transfers are worth a warning; a link error is not the rate limit.
    from dataclasses import replace

    window._show_result(replace(result, step_profiles=(), identification_profiles=()))
    assert "Open-Loop (Step)" not in window.acquisition_card.used_by.text()
    window._show_result(None)
    assert "Open-Loop (Step)" in window.acquisition_card.used_by.text()
    from pydaq.utils.arduino_benchmark import ClockRow
    from pydaq.utils.benchmark_boards import StreamCheck

    precision = result.profiles[0]
    peak = precision.peak_hz
    checks = (
        StreamCheck(peak * 1.2, 1, 0, error="Invalid PYDAQ4 stream: buffer overflow"),
        StreamCheck(peak * 1.1, 1, 0, error="Invalid PYDAQ4 stream: CRC mismatch"),
        *precision.stream.checks,
    )
    noisy = replace(
        result,
        tick_us=1.0124,
        comparison=(ClockRow(125, 0, 698.2, 0.52, 0.0), ClockRow(1000, 0, 698.1, 1.2, 0.0)),
        profiles=(
            replace(precision, stream=replace(precision.stream, checks=checks)),
            *result.profiles[1:],
        ),
    )
    report = report_text(noisy)
    assert "Board clock 1.24% slow" in report and "outside the usual oscillator tolerance" in report
    assert "Sessions on this board use at most 1 Mbaud." in report
    assert (
        "ADC noise (SD) Precision 0.5 codes · Performance 1.2 codes" in report
        and "rail" not in report
    )
    row = next(line for line in report.splitlines() if line.strip().startswith("Precision"))
    assert row.endswith("buffer overflow")
    assert "1 corrupted transfer (CRC or lost reply): check the USB cable or port." in report

    # A verified peak alone must never be presented as a recommended setting.
    unconfirmed = replace(result, control=replace(result.control, recommended_s=None))
    window._show_result(unconfirmed)
    assert "unconfirmed" in window.control_card.value.text().lower()
    row = next(
        line
        for line in report_text(unconfirmed).splitlines()
        if line.strip().startswith("Recommended")
    )
    assert row.split()[-1] == "unconfirmed"
    precision = replace(result.profiles[0], recommended_hz=None)
    unconfirmed = replace(result, profiles=(precision, *result.profiles[1:]))
    window._show_result(unconfirmed)
    assert "unconfirmed" in window.acquisition_card.value.text().lower()
    row = next(
        line
        for line in report_text(unconfirmed).splitlines()
        if line.strip().startswith("Precision")
    )
    assert "unconfirmed" in row and "Use Precision" not in report_text(unconfirmed)
    assert not port.is_open and firmware.pin(9) == 0


@pytest.fixture(
    scope="module",
    params=[
        ("UNO", 6, 5),
        ("NANO", 8, 7),
        ("MEGA", 16, 15),
        ("MEGA2560", 16, 15),
        ("LEONARDO", 12, 9),
    ],
)
def variant(tmp_path_factory, request):
    model, count, last = request.param
    return (
        build_sketch(tmp_path_factory, f"-DARDUINO_AVR_{model}", f"-DNUM_ANALOG_INPUTS={count}"),
        model,
        count,
        last,
    )


def test_adc_mux_selects_the_requested_board_inputs(variant):
    from pydaq.utils.arduino_blocks import begin_blocks
    from pydaq.utils.arduino_protocol import negotiate_timing

    board, model, count, last = variant
    port = Port(board)
    session = negotiate_timing(port, [count - 1, 0])
    parser = begin_blocks(port, session, session.channels, 240, "precision", None)
    assert (board.mux(0), board.mux(1)) == (7 if model == "LEONARDO" else 0, last)
    for _ in range(parser.scans):
        board.conversion(120, 1023)
        board.conversion(120, 0)
    port.write(b"")
    assert parser.feed(port.readline())[0].values[count - 1] == 0


def test_multichannel_scan_reports_quantization_and_filters_every_sample(firmware, tmp_path):
    import json

    import numpy as np

    from pydaq.data_acquisition import DataAcquisition

    port = ContinuousPort(firmware)
    obj = DataAcquisition(
        device="Arduino", channels=["A2", "A1", "A0"], ts=0.001, session_duration=0.1
    )
    obj.path = str(tmp_path)
    obj._open_serial = lambda: setattr(obj, "ser", port)
    with pytest.warns(UserWarning, match="999"):
        obj.data_acquisition_arduino(filter_coefs=[0.5, 0.5])
    from pathlib import Path

    folder = Path(obj.path)
    info = json.loads((folder / "timing.json").read_text())
    assert info["requested_s"] == 0.001 and info["programmed_us"] == 999
    times = np.loadtxt(folder / "time.dat")
    assert times.shape == (101, 3)
    np.testing.assert_allclose(times[:, 0], (np.arange(101) * 999 + 666) / 1e6)
    filtered = np.loadtxt(folder / "data_filtered.dat")
    np.testing.assert_allclose(filtered[:, 2], [2.5] + [5.0] * 100)


def test_missed_trigger_inside_final_block_invalidates_that_block(firmware):
    from pydaq.utils.arduino_blocks import BlockParser
    from pydaq.utils.arduino_schedule import packet

    port = Port(firmware)
    port.write(b"T:42\n")
    port.readline()
    port.write(packet("F", 42, 0, "0050050402"))
    for delta in (40, 40, 80, 40):
        firmware.conversion(delta, 100)
    port.write(b"")
    with pytest.raises(RuntimeError, match="missed ADC trigger"):
        BlockParser(42, [0, 2], 80).feed(port.readline())


def test_good_echo_with_corrupt_stream_falls_back_before_calibration(firmware, monkeypatch):
    from threading import Event

    from pydaq.utils.arduino_benchmark import compare_clocks
    from pydaq.utils.arduino_protocol import verify_firmware_v2

    class NoisyLink(ContinuousPort):
        received = 0

        def read(self, n):
            data = super().read(n)
            self.received += self.words
            if self.received > 1100 and self.words and self.baudrate == 2000000:
                return data[:-1] + bytes([data[-1] ^ 1])
            return data

    monkeypatch.setattr("time.sleep", lambda _: None)
    port = NoisyLink(firmware)
    assert verify_firmware_v2(port)
    rows = compare_clocks(port, [0, 1], Event())
    assert port.link_ceiling == 1000000 and firmware.linkSpeed() == 500000
    assert [row.khz for row in rows] == [125, 125, 250, 250, 500, 500, 1000, 1000]


def test_clock_scale_changes_hardware_period_and_export_without_changing_trigger_order(
    firmware, tmp_path
):
    import json

    import numpy as np

    from pydaq.data_acquisition import DataAcquisition

    port = ContinuousPort(firmware)
    port.tick_us = 1.0124
    obj = DataAcquisition(device="Arduino", channels=["A0"], ts=0.001, session_duration=0.1)
    obj.path = str(tmp_path)
    obj._open_serial = lambda: setattr(obj, "ser", port)
    obj.data_acquisition_arduino()
    from pathlib import Path

    folder = Path(obj.path)
    meta = json.loads((folder / "timing.json").read_text())
    assert meta["baud"] == 500000
    assert meta["tick_us"] == port.tick_us and port.dt == 988
    np.testing.assert_allclose(np.diff(np.loadtxt(folder / "time.dat")), 988 * port.tick_us / 1e6)


def test_one_millisecond_prbs_refills_the_compiled_firmware_queue(firmware, tmp_path, monkeypatch):
    import numpy as np

    from pydaq.system_identification import SystemIdentification

    class PrbsPort(ContinuousPort):
        period = None
        link_ceiling = 1_000_000

        def write(self, command, dt=0):
            if command.startswith(b"S:"):
                self.period = int(command[2:].split(b",", 1)[0])
            elif command == b"0\n":
                self.period = None
            return super().write(command, dt)

        def read(self, n):
            if self.period and not self.rx:
                self.write(b"", self.period - 56)
            return super().read(n)

    port = PrbsPort(firmware)
    obj = SystemIdentification(
        device="Arduino",
        ai_channels=["A0"],
        ao_channels=["D9"],
        ts=0.001,
        session_duration=0.5,
        var_tb=1,
        plot_mode="no",
    )
    obj.path = str(tmp_path)
    monkeypatch.setattr(obj, "_open_serial", lambda: setattr(obj, "ser", port))
    monkeypatch.setattr(obj, "_pace_chunks", lambda *args: None)
    monkeypatch.setattr(obj, "_try_identify", lambda *args: None)

    obj.system_identification_arduino()

    assert obj.timing.valid and obj.timing.parser.baud == 1_000_000
    assert len(obj.timing.events) > 128  # the firmware had to refill its output queue
    from pathlib import Path

    stamps = np.loadtxt(Path(obj.path) / "time.dat")
    assert len(stamps) == 500
    np.testing.assert_allclose(np.diff(stamps), 0.001, atol=1e-9)
    assert firmware.pin(9) == 0 and not port.is_open


def test_late_binary_command_cannot_swallow_stop_after_watchdog(firmware):
    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.arduino_schedule import _action, confirm, packet

    port = Port(firmware)
    port.pydaq4 = True
    port.write(b"T:42\n")
    port.readline()
    port.write(packet("U", 42, 1000000))
    port.write(packet("C", 42, 0, "0000271001"))
    port.readline()
    port.write(b"", 10000)
    with pytest.raises(RuntimeError, match="deadline"):
        confirm(port, 42, 0)
    port.write(_action(port, 42, 0, "9:255"))
    port.write(b"0\n")
    port.reset_input_buffer()
    assert firmware.linkSpeed() == 500000 and firmware.pin(9) == 0
    assert negotiate_timing(port, [0]).session is not None


def test_pid_session_survives_a_host_pause(firmware, qtbot, monkeypatch, errors):
    """A 40 ms pause of the computer (a window being dragged) skips one cycle, not the whole session."""
    import pydaq.pid_control as pid_control
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog
    from pydaq.utils.arduino_schedule import actuate

    class TickPort(Port):
        def read(self, n):
            if not self.rx:
                self.write(b"", 9944)
            return super().read(n)

        def close(self):
            self.is_open = False

    port = TickPort(firmware)
    monkeypatch.setattr(
        pid_control.PIDControl, "_open_serial", lambda self: setattr(self, "ser", port)
    )
    monkeypatch.setattr(pid_control.PIDControl, "_verify_arduino_firmware", lambda self: True)
    actions = []

    def paused_once(port_, clock, message):
        actions.append(message)
        if len(actions) == 5:
            port.write(b"", 40000)  # the computer stops for 40 ms between reading and acting
        actuate(port_, clock, message)

    monkeypatch.setattr(pid_control, "actuate", paused_once)
    dialog = PID_Control_Window_Dialog()
    qtbot.addWidget(dialog)
    dialog.check_board("arduino", "COM1", ["D9"], ["A0"], None, False)
    with pytest.warns(UserWarning, match="deadline"):
        dialog.set_parameters(1, 0, 0, 0, "1", "s+1", 2.0, "V", "", "", 0.01, "", False)
        qtbot.waitUntil(lambda: dialog.buffer.count >= 20, timeout=5000)
    dialog.go_back()
    assert not errors and dialog.pid.timing.overruns == 1
    assert len(actions) >= 21 and firmware.pin(9) == int(actions[-1].split(":")[2])


def test_timer_output_blocks_report_actual_ticks_and_hold_last_sample(firmware):
    import struct
    from binascii import crc_hqx

    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.arduino_schedule import packet

    port = Port(firmware)
    session = negotiate_timing(port, [0]).session
    port.write(b"H2\n")
    assert port.readline().strip() == b"PYDAQ4-G2"
    port.write(packet("J", session, 0, "000000C808100000003"))
    port.write(packet("K", session, 0, "00060005"))
    port.write(packet("R", session, 0))
    start = firmware.now()
    for dt, levels in [(200, (255, 0)), (204, (0, 255)), (196, (255, 255))]:
        port.write(b"", dt)
        assert (firmware.pin(9), firmware.pin(2)) == levels
        assert not port.rx
    port.write(b"", 200)
    assert firmware.pin(9) == firmware.pin(2) == 0
    frame = port.rx
    assert frame[:2] == b"\xa5G"
    assert crc_hqx(frame[2:-2], 65535) == int.from_bytes(frame[-2:], "big")
    nonce, index, status, count, first, *offsets = struct.unpack("<IIBBIHH", frame[2:-2])
    assert (nonce, index, status, count) == (session, 0, 5, 3)
    assert (first - start) & 0xFFFFFFFF == 200
    assert offsets == [204, 400]


@pytest.mark.parametrize("fault", ["stop", "underrun", "late", "invalid", "overflow"])
def test_timer_output_stops_and_releases_board(firmware, fault):
    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.arduino_schedule import packet

    port = Port(firmware)
    session = negotiate_timing(port, [0]).session
    port.write(packet("J", session, 0, "000000C808000000200"))
    port.write(packet("B", session, 0, "080"))
    port.write(packet("R", session, 0))
    port.write(b"", 200)
    assert firmware.pin(9) == 255
    if fault == "stop":
        port.write(b"0\n")
        assert not port.rx
    else:
        if fault == "invalid":
            port.write(packet("B", session, 2, "080"))
        elif fault == "overflow":
            for index in range(1, 257, 16):
                port.write(packet("B", session, index, "080" * 16))
        else:
            port.write(b"", 400 if fault == "late" else 200)
        assert port.rx[10:12] == bytes(
            [{"underrun": 1, "late": 4, "invalid": 3, "overflow": 7}[fault], 1]
        )
        port.rx = b""
    assert firmware.pin(9) == 0
    parser = negotiate_timing(port, [0])
    port.write(b"P:1,0\n")
    assert parser.feed(port.read(parser.size))


class OutputPort(Port):
    pydaq4 = True
    timer = True
    started = False
    elapsed = 0

    def write(self, command, dt=0):
        if command.startswith(b"H2"):
            self.compact = command == b"H2C\n"
        if command == b"H2\n" and not self.timer:
            return len(command)  # older firmware ignores the capability query
        if self.timer and command.startswith((b"!B", b"!K")):
            if not self.started:
                self.loaded = min(self.total, int(command[10:18], 16) + 16)
            assert len(command) <= 32  # two-channel refill fits twice in a USB packet
        if command.startswith((b"!G", b"!J")):
            self.period = int(command[18:26], 16)
            if self.period <= 100 and self.timer:
                assert self.compact
            self.op = command[1:2]
            self.total = int(command[29:37], 16)
        if command.startswith(b"!R"):
            if self.timer and hasattr(self, "loaded"):
                assert self.loaded == min(240, self.total)
            self.started = True
        return super().write(command, dt)

    def read(self, n):
        if self.started and not self.rx:
            self.elapsed += 1
            self.write(b"", self.period + {2: 4, 3: -4}.get(self.elapsed, 0))
        return super().read(min(n, 7) if self.started else n)


@pytest.mark.parametrize(
    "count,timer,us",
    [
        (24991, True, 200),
        (16, True, 200),
        (1, True, 200),
        (145, False, 200),
        (257, True, 50),
        (257, True, 67),
        (257, True, 100),
    ],
)
def test_fast_output_refills_and_preserves_measurements(firmware, count, timer, us):
    import numpy as np

    from pydaq.utils.arduino_schedule import generate
    from pydaq.utils.streaming import GrowableChannelBuffer

    port = OutputPort(firmware)
    port.timer = timer
    port.write(b"", (0xFFFFF000 - firmware.now()) & 0xFFFFFFFF)
    channels = ["D2", "D13"]
    data = np.resize([[0.0, 4.0], [5.0, 2.5]], (count, 2))
    buffer = GrowableChannelBuffer(channels)
    assert generate(port, channels, data, us / 1e6, buffer, lambda: False)
    assert port.op == (b"J" if timer else b"G")
    times, outputs = buffer.snapshot()
    expected = np.arange(count) * us / 1e6
    if count > 2:
        expected[1 if timer else 2] += 0.000004
    np.testing.assert_allclose(times, expected, atol=1e-12)
    for i, pin in enumerate(channels):
        np.testing.assert_array_equal(outputs[pin], 5.0 * (data[:, i] > 2.5))
    assert firmware.pin(2) == firmware.pin(13) == 0


@pytest.mark.parametrize("fault", ["crc", "stale", "late", "stop"])
def test_fast_output_only_publishes_confirmed_samples(firmware, fault):
    from binascii import crc_hqx

    import numpy as np

    from pydaq.utils.arduino_schedule import generate
    from pydaq.utils.streaming import GrowableChannelBuffer

    class FaultPort(OutputPort):
        def read(self, n):
            if self.started and not self.rx and self.elapsed == 18 and fault == "late":
                self.write(b"", 400)
            return super().read(n)

        def write(self, command, dt=0):
            size = super().write(command, dt)
            if self.rx.startswith(b"\xa5G") and self.rx[11] & 127 == 16:
                assert len(self.rx) == 26
            if self.rx.startswith(b"\xa5G") and fault in ("crc", "stale"):
                self.rx = self.rx[:2] + bytes([self.rx[2] ^ 1]) + self.rx[3:]
                if fault == "stale":
                    self.rx = self.rx[:-2] + crc_hqx(self.rx[2:-2], 65535).to_bytes(2, "big")
            return size

    port = FaultPort(firmware)
    buffer = GrowableChannelBuffer(["D9"])
    args = (
        port,
        ["D9"],
        np.full(48, 5.0),
        0.0002,
        buffer,
        lambda: fault == "stop" and port.elapsed == 5,
    )
    if fault == "stop":
        assert generate(*args) is False
    else:
        with pytest.raises(
            RuntimeError, match={"crc": "CRC", "stale": "Stale", "late": "deadline"}[fault]
        ):
            generate(*args)
    assert buffer.count == (18 if fault == "late" else 0)
    if fault in ("stop", "late"):
        assert firmware.pin(9) == 0


@pytest.mark.parametrize("missing", [0, 18])
def test_fast_output_retries_damaged_refill_before_queue_runs_dry(firmware, missing):
    import numpy as np

    from pydaq.utils.arduino_schedule import generate
    from pydaq.utils.streaming import GrowableChannelBuffer

    class DamagedRefill(OutputPort):
        attempts = 0

        def write(self, command, dt=0):
            if command.startswith(b"!K") and command[10:18] == b"000000F0":
                self.attempts += 1
                if self.attempts == 1:
                    command = command[:missing] + command[missing + 1 :]
            return super().write(command, dt)

    port = DamagedRefill(firmware)
    buffer = GrowableChannelBuffer(["D9"])
    assert generate(port, ["D9"], np.full(513, 5.0), 0.0002, buffer, lambda: False)
    assert port.attempts == 2 and buffer.count == 513


def test_fast_output_requires_updated_firmware_before_arming(firmware):
    import numpy as np

    from pydaq.utils.arduino_schedule import generate

    class LegacyG2(OutputPort):
        def write(self, command, dt=0):
            if command in (b"H2F\n", b"H2C\n"):
                return len(command)
            return super().write(command, dt)

    port = LegacyG2(firmware)
    with pytest.raises(ValueError, match="Upload the latest firmware"):
        generate(port, ["D9"], np.ones(16), 50e-6, None, lambda: False)
    assert not hasattr(port, "op")


@pytest.mark.parametrize("us", [50, 67])
def test_fast_output_packs_measured_avr_ticks_off_the_four_us_grid(firmware, us):
    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.arduino_schedule import _output_block, packet

    port = Port(firmware)
    session = negotiate_timing(port, [0]).session
    port.write(b"H2C\n")
    assert port.readline().strip() == b"PYDAQ4-G2"
    port.write(packet("J", session, 0, f"{us:08X}08000000010"))
    port.write(packet("K", session, 0, "AAAA"))
    port.write(packet("R", session, 0))
    start = firmware.now()
    ticks = []
    for i in range(1, 18):
        target = start + ((i * us + 3) & ~3) + (8 if i == 7 else 0)
        port.write(b"", target - firmware.now())
        ticks.append(target)
    assert len(port.rx) == 26
    assert _output_block(port, session, 0, 16, None, 0.1, us) == (5, ticks[:16])


@pytest.mark.parametrize("jitter", [0, 32])
@pytest.mark.parametrize("pins", [[9], [10, 9]])
def test_fast_refills_four_words_in_order(firmware, jitter, pins):
    import numpy as np

    from pydaq.utils.arduino_schedule import generate
    from pydaq.utils.streaming import GrowableChannelBuffer

    class PinMonitor(OutputPort):
        levels = []
        refills = 0
        confirmations = 0

        def write(self, command, dt=0):
            if self.started and dt:
                dt += 2 if self.elapsed % 2 else -2  # AVR micros() advances in 4 us increments.
                dt += {7: jitter, 8: -jitter}.get(self.elapsed, 0)
            if self.started and command.startswith(b"!"):
                self.refills += 1
            size = super().write(command, dt)
            if self.started and dt:
                if self.rx.startswith(b"\xa5G"):
                    self.confirmations += 1
                self.levels.append([firmware.pin(pin) for pin in pins])
            return size

    port = PinMonitor(firmware)
    data = np.random.default_rng(1).uniform(0, 5, (365, len(pins)))
    channels = [f"D{pin}" for pin in pins]
    buffer = GrowableChannelBuffer(channels)
    assert generate(port, channels, data, 50e-6, buffer, lambda: False)
    expected = ((np.arange(1, 366) * 50 + 3) & ~3) - 52
    expected[1] += 4  # OutputPort delays the second tick.
    expected[6] += jitter
    np.testing.assert_allclose(buffer.snapshot()[0], expected / 1e6, atol=1e-12)
    assert port.refills == 2
    assert port.confirmations == (13 if jitter else 12)
    np.testing.assert_array_equal(port.levels[:-1], (data > 2.5) * 255)
    assert not any(port.levels[-1])


@pytest.mark.parametrize("packed", [True, False])
def test_adc_stream_round_trips_every_code_with_legacy_fallback(firmware, packed):
    import numpy as np

    from pydaq.utils.arduino_blocks import OVERHEAD, begin_blocks
    from pydaq.utils.arduino_protocol import negotiate_timing

    class ADCBoard(Port):
        def write(self, command, dt=0):
            if command == b"HADC\n" and not packed:
                return len(command)
            return super().write(command, dt)

    port = ADCBoard(firmware)
    session = negotiate_timing(port, [0, 1])
    parser = begin_blocks(port, session, [0, 1], 100, "performance", 500000, vref=1023.0)
    words = 80 if packed else 48
    assert parser.size == OVERHEAD + (100 if packed else 96)
    for start in range(0, 1024, words):
        codes = np.arange(start, start + words) % 1024
        for value in codes:
            firmware.conversion(50, int(value))
        port.write(b"")
        assert len(port.rx) == parser.size
        assert not parser.decode(port.read(30))
        [(index, data)] = parser.decode(port.read(parser.size))
        assert index == start // 2
        np.testing.assert_array_equal(data.ravel(), codes)
    port.write(b"0\n")


@pytest.mark.parametrize("dense", [False, True])
def test_excited_blocks_apply_only_after_the_last_channel(firmware, dense):
    from binascii import crc_hqx

    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.arduino_schedule import packet

    port = Port(firmware)
    session = negotiate_timing(port, [0, 1]).session
    port.write(b"HX\n")
    assert port.readline().strip() == b"PYDAQ4-X1"
    port.write(
        packet(
            "X", session, 8 if dense else 3, "00C80304040A00FF" + ("0103" if dense else "00090A")
        )
    )
    if dense:
        port.write(packet("L", session, 0, "0000" + "FFFF" + "80" * 4))
    port.write(packet("R", session, 0))
    previous = 0
    for i, expected in enumerate(
        [0, 0, 255, 255, 128, 128, 128, 128] if dense else [0] * 3 + [255] * 5
    ):
        firmware.conversion(100, i)
        for pin in [3] if dense else [9, 10]:
            assert firmware.pin(pin) == previous
        firmware.conversion(100, i)
        for pin in [3] if dense else [9, 10]:
            assert firmware.pin(pin) == expected
        previous = expected
        if i % 4 == 3:
            port.write(b"")
            frame = port.readline()
            assert len(frame) == 36
            assert crc_hqx(frame[2:-2], 65535) == int.from_bytes(frame[-2:], "big")
            if dense:
                assert [bool(x) for x in frame[-6:-2]] == [
                    k in {0, 2, 4} for k in range(i - 3, i + 1)
                ]
            else:
                assert frame[-6:-2] == (bytes([0, 1, 3, 1]) if i == 3 else bytes(4))
    port.write(b"0\n")
    assert not any(firmware.pin(p) for p in [3, 9, 10])


def test_excitation_underrun_stops_instead_of_repeating_duty(firmware):
    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.arduino_schedule import packet

    port = Port(firmware)
    session = negotiate_timing(port, [0]).session
    port.write(packet("X", session, 9, "00C80104040AFF000103"))
    port.write(packet("L", session, 0, "FF"))
    port.write(packet("R", session, 0))
    firmware.conversion(200, 0)
    assert firmware.pin(3) == 255
    firmware.conversion(200, 100)
    port.write(b"")
    assert port.rx[18] == 4 and firmware.pin(3) == 0


@pytest.mark.parametrize("profile", ["performance", "precision"])
def test_excited_parser_preserves_scan_order_and_confirms_edge(firmware, profile):
    from pydaq.utils.arduino_blocks import excited_blocks
    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.streaming import BoardTime

    port = Port(firmware)
    port.pydaq4 = True
    session = negotiate_timing(port, [1, 0], [9])
    session.baud = 500000
    session.board = "UNO"
    clock = BoardTime(session, ["A1", "A0"], 0.0004, 400)
    parser = excited_blocks(port, clock, [9], profile, pwm=False)
    parser.start(port, 0, 255, parser.scans - 1)
    assert parser.size == 22 + parser.scans * 2 * parser.wire_bits // 8 + 4
    for i in range(2):
        for _ in range(parser.scans):
            firmware.conversion(200, 0)
            firmware.conversion(200, 1023)
        port.write(b"")
        assert not parser.feed(port.read(24))
        frames = parser.feed(port.read(parser.size))
        assert frames[0].times == (i * parser.scans * 400 + 200, i * parser.scans * 400)
        assert frames[0].values == {0: 0, 1: 5}
        assert frames[0].applied == (parser.scans - 1 if i else None)
        assert frames[-1].applied == (parser.scans - 1 if i else 0)
    assert frames[0].applied_us == parser.scans * 400 - 200
    port.write(b"0\n")


class ExcitationPort(ContinuousPort):
    output = 9

    def read(self, n):
        if self.words and not self.rx:
            for _ in range(self.words):
                self.firmware.conversion(
                    self.dt, round(self.firmware.pin(self.output) * 1023 / 255)
                )
            self.write(b"")
        return super().read(n)


@pytest.mark.parametrize("low,high", [(0, 5), (5, 0)])
def test_step_matches_loopback_at_every_scan(firmware, tmp_path, low, high):
    import numpy as np

    from pydaq.open_loop_experiment import OpenLoopExperiment

    port = ExcitationPort(firmware)
    obj = OpenLoopExperiment(
        device="Arduino",
        ai_channels=["A0", "A1"],
        ao_channels=["D9"],
        ts=0.0002,
        step_time=0.003,
        session_duration=0.012,
        adc_profile="performance",
        step_min=low,
        step_max=high,
    )
    obj.path = str(tmp_path)
    obj._open_serial = lambda: setattr(obj, "ser", port)
    obj.open_loop_experiment_arduino()
    assert obj.arduino_step_state == "complete" and obj.timing.valid
    assert [i for i, _ in obj.timing.events] == [0, 15]
    from pathlib import Path

    folder = Path(obj.path)
    np.testing.assert_array_equal(
        np.loadtxt(folder / "input.dat"), np.loadtxt(folder / "output.dat")
    )
    assert firmware.pin(9) == 0


def test_fast_prbs_refills_without_shifting_model_inputs(firmware, tmp_path):
    import numpy as np

    from pydaq.system_identification import SystemIdentification

    port = ExcitationPort(firmware)
    obj = SystemIdentification(
        device="Arduino",
        ai_channels=["A0"],
        ao_channels=["D9"],
        ts=0.0002,
        session_duration=0.15,
        var_tb=1,
        plot_mode="no",
    )
    obj.path = str(tmp_path)
    obj._open_serial = lambda: setattr(obj, "ser", port)
    obj._pace_chunks = lambda *args: None
    pairs = []
    obj._try_identify = lambda u, y: pairs.append((u, y))
    obj.system_identification_arduino()
    assert obj.timing.valid and len(obj.timing.events) > 128
    u, y = pairs[0]
    np.testing.assert_array_equal(u[:-1], y[1:])
    from pathlib import Path

    folder = Path(obj.path)
    np.testing.assert_array_equal(
        np.loadtxt(folder / "input.dat"), np.loadtxt(folder / "output.dat")
    )
    assert firmware.pin(9) == 0 and not port.is_open


def test_binary_excitation_fits_one_uart_burst_per_block(firmware):
    import numpy as np

    from pydaq.utils.arduino_blocks import excited_blocks
    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.streaming import BoardTime

    class LimitedPort(ContinuousPort):
        packets = []

        def write(self, command, dt=0):
            if command.startswith((b"!L", b"!P")):
                self.packets.append(command)
            return super().write(command, dt)

    port = LimitedPort(firmware)
    port.pydaq4 = True
    session = negotiate_timing(port, [0])
    session.baud = 500000
    clock = BoardTime(session, ["A0"], 0.0001, 100)
    parser = excited_blocks(port, clock, [9], "performance", pwm=False)
    duty = np.resize([0, 255, 255, 0, 255], 513)
    parser.start(port, 0, 0, len(duty), duties=duty)
    while parser.frames_received < len(duty):
        port.packets.clear()
        frames = parser.read(port)
        assert sum(map(len, port.packets)) <= 63
        for f in frames:
            if 0 < f.seq <= len(duty):
                assert duty[f.applied] == duty[f.seq - 1]
    port.write(b"0\n")


def test_binary_queue_survives_a_host_pause_longer_than_128_scans(firmware):
    import numpy as np

    from pydaq.utils.arduino_blocks import excited_blocks
    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.streaming import BoardTime

    port = ContinuousPort(firmware)
    port.pydaq4 = True
    session = negotiate_timing(port, [0])
    session.baud = 500000
    clock = BoardTime(session, ["A0"], 0.0001, 100)
    parser = excited_blocks(port, clock, [9], "performance", pwm=False)
    duty = np.resize([255, 0, 255, 0, 0], 2501)
    parser.start(port, 0, 0, len(duty), duties=duty)
    for i, value in enumerate(duty):
        firmware.conversion(100, 0)
        assert firmware.pin(9) == value
        if (i + 1) % parser.scans == 0:
            port.write(b"")
            parser.feed(port.readline())
            if (i + 1) % (parser.scans * 6) == 0:
                parser.refill(port)
    port.write(b"0\n")


def test_live_duty_cycle_wraps_across_multiple_refills(firmware):
    import numpy as np

    from pydaq.system_identification import SystemIdentification
    from pydaq.utils.live_identification import LiveHistory

    port = ExcitationPort(firmware)
    port.output = 3
    obj = SystemIdentification(
        device="Arduino",
        ai_channels=["A0"],
        ao_channels=["D3"],
        ts=0.0005,
        session_duration=0.15,
        var_tb=1,
        prbs_bits=4,
        ao_min=1.0,
        ao_max=4.0,
        save=False,
    )
    obj._open_serial = lambda: setattr(obj, "ser", port)
    signal = obj._live_excitation("arduino")
    with LiveHistory() as history:

        def update(session):
            if history.count > 300:
                session.request_stop()

        obj._run_live_acquisition("arduino", signal, history, update)
        assert not obj.identification_error
        _, data = history.snapshot(slice(0, 300))
        np.testing.assert_allclose(
            data["inp"], signal.duty[np.arange(1, 301) % len(signal.duty)] * 5 / 255
        )
    assert firmware.pin(3) == 0 and not port.is_open


def test_static_plateau_advances_only_after_confirmed_event(firmware):
    from pydaq.system_identification import SystemIdentification
    from pydaq.utils.live_identification import LiveHistory
    from pydaq.utils.static_identification import StaticSweepSettings

    port = ExcitationPort(firmware)
    port.output = 3
    obj = SystemIdentification(
        device="Arduino", ai_channels=["A0"], ao_channels=["D3"], ts=0.0005, save=False
    )
    obj._open_serial = lambda: setattr(obj, "ser", port)
    sweep = StaticSweepSettings(low=1.0, high=4.0, points=5, min_hold=0.02, max_hold=0.5).plan(
        obj.ts, arduino=True
    )
    with LiveHistory() as history:
        obj._run_live_acquisition("arduino", sweep, history, lambda session: None)
    assert not obj.identification_error and sweep.done
    assert len(sweep.events) == len(sweep.levels)
    assert firmware.pin(3) == 0


def test_benchmark_confirms_every_binary_write_while_holding_d9_low(firmware):
    import numpy as np

    from pydaq.utils.arduino_blocks import excited_blocks
    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.streaming import BoardTime

    port = ContinuousPort(firmware)
    port.pydaq4 = True
    session = negotiate_timing(port, [0])
    session.baud = 500000
    clock = BoardTime(session, ["A0"], 0.0002, 200)
    parser = excited_blocks(port, clock, [9], "performance", pwm=False)
    parser.start(port, 0, 0, 2048, duties=np.zeros(1, dtype=int), benchmark=True)
    for _ in range(28):
        frames = parser.read(port)
        assert all(f.applied == f.seq - 1 for f in frames if f.seq)
        assert firmware.pin(9) == 0
    port.write(b"0\n")


@pytest.mark.parametrize("workload", ["X1 digital step", "X1 binary identification"])
def test_fast_excitation_warns_only_for_matching_benchmark(firmware, monkeypatch, workload):
    import numpy as np

    from pydaq.utils import arduino_calibration as calibration
    from pydaq.utils.arduino_blocks import excited_blocks
    from pydaq.utils.arduino_protocol import negotiate_timing
    from pydaq.utils.streaming import BoardTime

    port = ContinuousPort(firmware)
    session = negotiate_timing(port, [0], [9])
    port.pydaq4 = True
    port.pydaq_version = "PYDAQ4"
    session.baud = 500000
    expected = calibration.settings(
        port, session.board, [0], [9], session.baud, "performance", workload
    )
    monkeypatch.setattr(
        calibration, "read", lambda cfg: {"recommended_us": 250} if cfg == expected else None
    )
    clock = BoardTime(session, ["A0"], 0.0002, 200)
    parser = excited_blocks(port, clock, [9], "performance", pwm=False)
    duties = None if workload == "X1 digital step" else np.array([0, 255])
    with pytest.warns(UserWarning, match=f"{workload} benchmark recommends at least 250"):
        parser.start(port, 0, 255, 2, duties=duties)
    port.write(b"0\n")
