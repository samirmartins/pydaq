"""The benchmark on simulated boards, in real time: it measures the clock itself."""

import threading
import time

import fakes
import pytest

from pydaq.utils.arduino_protocol import min_stream_period_us
from pydaq.utils.benchmark_boards import BenchmarkError, benchmark_arduino, benchmark_nidaq

FAST = dict(stream_s=0.2, probe_s=0.2, check_s=0.2)


def run_arduino(n_inputs=1, stop=None, log=None):
    return benchmark_arduino(
        "COM1", n_inputs, stop or threading.Event(), log or (lambda message: None), **FAST
    )


def test_arduino_stream_starts_at_what_the_serial_link_carries(arduino):
    result = run_arduino(n_inputs=2)
    period = min_stream_period_us(2)
    assert f"S:{period},3" in arduino.sent
    assert result.stream.ts == pytest.approx(period * 1e-6)
    assert result.stream.limit == "timed stream"
    assert result.inputs == ("A0", "A1") and result.output == "D9"


def test_arduino_control_reads_the_inputs_and_writes_zero(arduino):
    result = run_arduino(n_inputs=2)
    assert "P:3,0|9:0" in arduino.sent
    assert result.control.ts is not None and result.control.checks[-1].ok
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
    write = arduino.write
    pending = iter([True] * 4)
    monkeypatch.setattr(
        arduino, "write", lambda cmd: None if cmd == b"V\n" and next(pending, False) else write(cmd)
    )
    assert run_arduino().stream.ts is not None


def test_cancelling_gives_no_result_and_frees_the_port(arduino):
    stop = threading.Event()
    assert run_arduino(stop=stop, log=lambda message: stop.set()) is None
    assert not arduino.is_open and arduino.sent[-1] == "0"


def test_clock_check_retries_when_first_period_is_unsafe():
    from pydaq.utils.benchmark import ControlResult, PeriodCheck, summarize_round_trip
    from pydaq.utils.benchmark_boards import verify_feedback

    base = ControlResult(summarize_round_trip([0.001]), (PeriodCheck(0.002, 10, 0.0, 0.0),))

    def trial(ts):
        if ts < 0.005:
            raise RuntimeError("stale command")
        return "B", [0.0, ts, ts * 2]

    result, mode = verify_feedback(base, trial, threading.Event())
    assert result.ts == 0.005 and mode == "B" and not result.checks[0].ok


def run_nidaq(n_inputs=1, channel="Dev1/ai0"):
    return benchmark_nidaq(channel, n_inputs, threading.Event(), lambda message: None, **FAST)


def test_nidaq_stream_starts_at_the_rate_the_driver_reports(nidaq):
    nidaq.devices[0].ai_max_single_chan_rate = 20000.0
    result = run_nidaq()
    assert nidaq.tasks[0].timing.rate == 20000
    assert result.stream.ts == pytest.approx(5e-5) and result.stream.limit == "board"


def test_nidaq_inputs_share_the_multichannel_rate(nidaq):
    nidaq.devices[0].ai_max_single_chan_rate = 50000.0
    nidaq.devices[0].ai_max_multi_chan_rate = 100000.0
    result = run_nidaq(n_inputs=4)
    assert nidaq.tasks[0].timing.rate == 25000
    assert nidaq.tasks[0].ai_channels.names == [f"Dev1/ai{i}" for i in range(4)]
    assert result.inputs == tuple(f"Dev1/ai{i}" for i in range(4))


def test_nidaq_without_a_reported_rate_starts_at_a_safe_guess(nidaq):
    result = run_nidaq()
    assert (
        result.stream.ts == pytest.approx(1 / 50000) and result.stream.limit == "fastest rate tried"
    )


def test_nidaq_rate_that_overflows_moves_to_a_lower_one(nidaq, monkeypatch):
    from nidaqmx.errors import DaqError

    nidaq.devices[0].ai_max_single_chan_rate = 20000.0
    real = fakes.FakeTask.read

    def read(self, *args, **kwargs):
        if self.timing.rate == 20000:
            raise DaqError(
                "The application is not able to keep up with the hardware acquisition.", -200279
            )
        return real(self, *args, **kwargs)

    monkeypatch.setattr(fakes.FakeTask, "read", read)
    result = run_nidaq()
    assert "keep up" in result.stream.checks[0].error
    assert result.stream.ts == pytest.approx(1e-4) and result.stream.limit == "this computer"
    assert nidaq.closed == len(nidaq.tasks)


def test_nidaq_control_writes_zero_and_closes_every_task(nidaq):
    result = run_nidaq()
    assert result.output == "Dev1/ao0" and set(nidaq.written) == {0.0}
    assert result.control.ts is not None
    assert nidaq.closed == len(nidaq.tasks)


def test_nidaq_without_analog_output_only_reads(nidaq):
    nidaq.devices[0].ao_physical_chans = type(nidaq.devices[0].ao_physical_chans)([])
    result = run_nidaq()
    assert result.output is None and not nidaq.written and result.control.ts is not None


def test_nidaq_without_driver(nidaq, no_driver):
    with pytest.raises(BenchmarkError, match="driver not found"):
        run_nidaq()


def test_nidaq_with_fewer_inputs_than_asked(nidaq):
    with pytest.raises(BenchmarkError, match="has 2 inputs from Dev1/ai2"):
        run_nidaq(n_inputs=3, channel="Dev1/ai2")
    assert not nidaq.tasks


def test_nidaq_task_is_closed_when_the_channel_fails(nidaq, monkeypatch):
    real = fakes.FakeTask.__init__

    def init(self, *args):
        real(self, *args)
        self.ai_channels.add_ai_voltage_chan = lambda *a, **k: (_ for _ in ()).throw(
            OSError("bad channel")
        )

    monkeypatch.setattr(fakes.FakeTask, "__init__", init)
    with pytest.raises(OSError, match="bad channel"):
        run_nidaq()
    assert nidaq.tasks and nidaq.closed == len(nidaq.tasks)


@pytest.fixture
def loads(monkeypatch):
    """Readings that each control cycle passes to its control law."""
    from pydaq.utils import benchmark_boards

    seen = []

    class Spy(benchmark_boards.ControlLoad):
        def __call__(self, readings):
            seen.append(list(readings))
            return super().__call__(readings)

    monkeypatch.setattr(benchmark_boards, "ControlLoad", Spy)
    return seen


def test_arduino_control_runs_the_control_law_on_every_reading(arduino, loads):
    arduino.plant = fakes.constant(ch0=2.5, ch1=1.0)
    result = run_arduino(n_inputs=2)
    cycles = result.control.round_trip.cycles + sum(check.cycles for check in result.control.checks)
    assert len(loads) == cycles
    assert loads[0] == pytest.approx([2.5, 1.0], abs=5 / 1023)


def test_nidaq_control_runs_the_control_law_on_every_reading(nidaq, loads):
    nidaq.plant = fakes.constant(ch0=2.5)
    result = run_nidaq()
    cycles = result.control.round_trip.cycles + sum(check.cycles for check in result.control.checks)
    assert len(loads) == cycles and loads[0] == [2.5]


def test_benchmark_rejects_slow_board_even_if_usb_is_fast(arduino):
    arduino.jitter = {k: min(k, 200) * 200 for k in range(1, 65536)}
    check = run_arduino().stream.checks[0]
    assert not check.ok and check.measured_hz < check.rate_hz


def test_ni_benchmark_uses_effective_rate_and_rejects_skipped_scans(nidaq, monkeypatch):
    monkeypatch.setattr(fakes._FakeTiming, "samp_clk_rate", 19500.0)
    nidaq.devices[0].ai_max_single_chan_rate = 20000.0
    result = run_nidaq()
    assert result.stream.ts == pytest.approx(1 / 19500)
    assert "simulated" in result.board.lower()
    monkeypatch.setattr(fakes.FakeTask, "curr_read_pos", property(lambda t: t._read_pos + 1))
    result = run_nidaq()
    assert result.stream.ts is None and all(c.lost == 1 for c in result.stream.checks)


def test_arduino_output_the_board_lacks_is_not_driven(arduino):
    with pytest.raises(Exception, match="UNO has D2 to D19"):
        benchmark_arduino("COM1", 1, threading.Event(), lambda message: None, **FAST, pin=44)
    assert not any("44:" in c for c in arduino.sent)
