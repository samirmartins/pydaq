"""The benchmark on simulated boards, in real time: it measures the clock itself."""

import threading
import time

import pytest

import fakes
from pydaq.utils.arduino_protocol import min_stream_period_us
from pydaq.utils.benchmark_boards import BenchmarkError, benchmark_arduino

FAST = dict(stream_s=0.2, probe_s=0.2, check_s=0.2)


def run_arduino(n_inputs=1, stop=None, log=None):
    return benchmark_arduino("COM1", n_inputs, stop or threading.Event(), log or (lambda message: None), **FAST)


def test_arduino_stream_starts_at_what_the_serial_link_carries(arduino):
    result = run_arduino(n_inputs=2)
    period = min_stream_period_us(2)
    assert f"S:{period},3" in arduino.sent
    assert result.stream.ts == pytest.approx(period * 1e-6)
    assert result.stream.limit == "serial link"
    assert result.inputs == ("A0", "A1") and result.output == "D9"


def test_arduino_control_reads_the_inputs_and_writes_zero(arduino):
    result = run_arduino(n_inputs=2)
    assert "P:3|9:0" in arduino.sent
    assert result.control.ts >= 0.001 and result.control.checks[-1].ok
    assert not arduino.is_open


def test_arduino_slower_than_the_rate_is_not_approved(arduino, monkeypatch):
    real = fakes.FakeArduino.read

    def read(self, *args, **kwargs):
        if self._stream_mask:
            time.sleep(0.06)  # twice the 30 ms of a chunk
        return real(self, *args, **kwargs)

    monkeypatch.setattr(fakes.FakeArduino, "read", read)
    result = run_arduino()
    assert not result.stream.checks[0].ok and result.stream.ts is None


def test_arduino_without_the_firmware_is_not_measured(arduino):
    arduino.legacy_firmware = True
    with pytest.raises(BenchmarkError, match="Firmware not detected"):
        run_arduino()
    assert not any(cmd.startswith(("S:", "P:")) for cmd in arduino.sent) and not arduino.is_open


def test_busy_port_is_reported(arduino):
    arduino.fail_open = True
    with pytest.raises(BenchmarkError, match="not possible to open COM1"):
        run_arduino()


def test_arduino_that_is_still_booting_is_waited_for(arduino, monkeypatch):
    answers = iter([b""] * 4 + [b"PYDAQ2.1\r\n"])
    monkeypatch.setattr(arduino, "readline", lambda: next(answers))
    assert run_arduino().stream.ts is not None


def test_cancelling_gives_no_result_and_frees_the_port(arduino):
    stop = threading.Event()
    assert run_arduino(stop=stop, log=lambda message: stop.set()) is None
    assert not arduino.is_open and arduino.sent[-1] == "0"
