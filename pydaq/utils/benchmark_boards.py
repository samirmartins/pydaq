"""Performance Benchmark on a real board: what the user can ask of it, for acquisition and for control."""

from __future__ import annotations

import time
from dataclasses import dataclass

import serial

from pydaq.utils.arduino_protocol import (
    BAUD_RATE_V2,
    BinaryFrameParser,
    encode_poll,
    encode_start_stream,
    encode_stop,
    min_stream_period_us,
    poll,
    verify_firmware_v2,
)
from pydaq.utils.base import FIRMWARE_MISSING
from pydaq.utils.benchmark import ControlResult, benchmark_control, keeps_rate, measured_rate, nice_period
from pydaq.utils.timing import compute_chunk_size

STREAM_TRIES = 4  # periods tried for acquisition, from the fastest one


class BenchmarkError(Exception):
    """The benchmark could not measure the board; the message says why."""


@dataclass(frozen=True)
class StreamCheck:
    """A hardware-timed stream, like Data Acquisition, Filters, Step Response and System Identification."""

    rate_hz: float
    expected: int
    received: int
    lost: int = 0
    corrupted: int = 0
    measured_hz: float | None = None
    error: str = ""

    @property
    def ok(self) -> bool:
        return (
            not self.error
            and self.received >= self.expected
            and self.lost == 0
            and self.corrupted == 0
            and keeps_rate(self.measured_hz, self.rate_hz)
        )


@dataclass(frozen=True)
class StreamResult:
    checks: tuple
    ts: float | None  # shortest period that passed
    limit: str | None  # what sets that period: the board's link, the board, or this computer


@dataclass(frozen=True)
class BenchmarkResult:
    board: str
    inputs: tuple
    output: str | None
    stream: StreamResult
    control: ControlResult


def _stream_ladder(check, periods, stop_event, log, first_limit):
    """Try ``periods`` from the shortest one and keep the first that passes, or None if cancelled."""
    checks = []
    for period in periods:
        if stop_event.is_set():
            return None
        log(f"Acquisition: streaming at {1 / period:.0f} Hz...")
        result = check(period)
        if result is None:
            return None
        checks.append(result)
        if result.ok:
            return StreamResult(tuple(checks), ts=period, limit=first_limit if len(checks) == 1 else "this computer")
    return StreamResult(tuple(checks), ts=None, limit=None)


def _longer_periods(first, count):
    periods = [first]
    while len(periods) < count:
        periods.append(nice_period(periods[-1] * 1.01))
    return periods


def _arduino_stream(ser, channels, period, duration_s, stop_event):
    period_us = round(period * 1e6)
    rate = 1e6 / period_us
    frame_len = 6 + 2 * len(channels)
    expected = max(2, round(rate * duration_s))
    parser = BinaryFrameParser()
    received, arrivals = 0, []
    ser.reset_input_buffer()
    ser.write(encode_start_stream(period_us, channels))
    deadline = time.perf_counter() + 1.5 * duration_s + 0.2
    try:
        while received < expected and time.perf_counter() < deadline:
            if stop_event.is_set():
                return None
            chunk = compute_chunk_size(rate, chunk_s=0.03, remaining=expected - received)
            raw = ser.read(max(frame_len * chunk, getattr(ser, "in_waiting", 0) or 0))
            if not raw:
                break
            received += len(parser.feed(raw))
            arrivals.append((time.perf_counter(), received))
    finally:
        ser.write(encode_stop())
        time.sleep(0.05)  # frames still on the USB cable would look like losses at the next period
    return StreamCheck(
        rate_hz=rate,
        expected=expected,
        received=received,
        lost=parser.dropped_frames,
        corrupted=parser.checksum_errors,
        measured_hz=measured_rate(arrivals),
    )


def _arduino_cycle(ser, channels, pin):
    parser = BinaryFrameParser()
    command = encode_poll(channels, {pin: 0})
    frame_len = 6 + 2 * len(channels)

    def cycle():
        _, frames = poll(ser, parser, command, frame_len)
        if not frames:
            raise TimeoutError("The Arduino stopped answering.")

    return cycle


def benchmark_arduino(port, n_inputs, stop_event, log, stream_s=1.0, probe_s=2.0, check_s=2.0, pin=9):
    """Benchmark inputs A0..A(n-1) and output ``pin``, which is held at 0. Returns None if cancelled."""
    channels = list(range(n_inputs))
    try:
        ser = serial.Serial(port, BAUD_RATE_V2, timeout=0.05)
    except serial.SerialException as err:
        raise BenchmarkError(f"It was not possible to open {port}: {err}") from err
    try:
        if not verify_firmware_v2(ser):
            raise BenchmarkError(FIRMWARE_MISSING.removeprefix("[PYDAQ] "))
        periods = _longer_periods(min_stream_period_us(n_inputs) * 1e-6, STREAM_TRIES)
        stream = _stream_ladder(
            lambda period: _arduino_stream(ser, channels, period, stream_s, stop_event),
            periods, stop_event, log, first_limit="serial link",
        )
        if stream is None:
            return None
        log("Control: measuring the round trip...")
        control = benchmark_control(_arduino_cycle(ser, channels, pin), stop_event, probe_s, check_s)
        if control is None:
            return None
        return BenchmarkResult(
            board=f"Arduino on {port}",
            inputs=tuple(f"A{ch}" for ch in channels),
            output=f"D{pin}",
            stream=stream,
            control=control,
        )
    finally:
        try:
            ser.write(encode_stop())
        except Exception:
            pass
        ser.close()
