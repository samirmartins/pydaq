"""Performance Benchmark on a real board: what the user can ask of it, for acquisition and for control."""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
import serial

from pydaq.backends.runner import benchmark_industrial as benchmark_industrial
from pydaq.backends.runner import benchmark_modbus as benchmark_modbus
from pydaq.backends.runner import benchmark_opcua as benchmark_opcua
from pydaq.utils.arduino_protocol import (
    BAUD_RATE_V2,
    LinkError,
    encode_poll,
    encode_start_stream,
    encode_stop,
    min_stream_period_us,
    negotiate_timing,
    poll,
    verify_firmware_v2,
)
from pydaq.utils.base import FIRMWARE_MISSING, System, is_nidaq_available, nidaqmx
from pydaq.utils.benchmark import (
    ControlLoad,
    ControlResult,
    PeriodCheck,
    benchmark_control,
    keeps_rate,
    measured_rate,
    nice_period,
)
from pydaq.utils.nidaq_engine import (
    DaqError,
    SingleSampleIO,
    configure_ai_continuous,
    read_ai_chunk,
)
from pydaq.utils.timing import compute_chunk_size

STREAM_TRIES = 4  # periods tried for acquisition, from the fastest one
NIDAQ_GUESSED_RATE = (
    50000.0  # first rate tried when the driver does not report the device's maximum
)


class BenchmarkError(Exception):
    """The benchmark could not measure the board; the message says why."""


class FirmwareRequired(BenchmarkError):
    def __init__(self, port, message):
        super().__init__(message)
        self.port = port


@dataclass(frozen=True)
class StreamCheck:
    """A hardware-timed stream, like Data Acquisition, Filters, Open-Loop Experiment (step) and System Identification."""

    rate_hz: float
    expected: int
    received: int
    lost: int = 0
    corrupted: int = 0
    measured_hz: float | None = None
    error: str = ""
    host_hz: float | None = None
    p99_us: float | None = None
    max_us: float | None = None
    mean_us: float | None = None
    high_water: int = 0

    @property
    def ok(self) -> bool:
        return (
            not self.error
            and self.received >= self.expected
            and self.lost == 0
            and self.corrupted == 0
            and keeps_rate(self.measured_hz, self.rate_hz)
            and keeps_rate(self.host_hz, self.rate_hz)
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
    timing: str = "Host paced"
    profiles: tuple = ()
    calibrated: bool = False
    comparison: tuple = ()
    tick_us: float = 1.0
    step_profiles: tuple = ()
    identification_profiles: tuple = ()


def verify_feedback(base, trial, stop_event):
    """Validate the host candidate in two independent runs with real feedback pacing."""
    ts = base.ts
    if not ts:
        return base, "Host limit not reached"
    checks = []
    mode = "Clock check failed"
    for _ in range(8):
        cycles = 0
        jitter = 0.0
        try:
            for _repeat in range(2):
                if stop_event.is_set():
                    return None, mode
                mode, times = trial(ts)
                if stop_event.is_set():
                    return None, mode
                if len(times) < 2:
                    raise RuntimeError("Incomplete timing check")
                cycles += len(times)
                jitter = max(jitter, float(np.percentile(abs(np.diff(times) - ts), 99)))
                if jitter > max(16e-6, ts * 0.1):
                    raise RuntimeError("Irregular clock")
        except (DaqError, RuntimeError, TimeoutError, ValueError):
            checks.append(PeriodCheck(ts, cycles, 1.0, jitter))
            if ts >= 0.1:
                break
            ts = nice_period(ts * 1.01)
        else:
            checks.append(PeriodCheck(ts, cycles, 0.0, jitter))
            break
    return ControlResult(base.round_trip, tuple(checks)), mode


def _scheduled_trial(ser, channels, pin, ts, duration, stop, metrics=None):
    from .arduino_schedule import actuate, enable
    from .streaming import BoardTime

    if metrics is not None:
        from pydaq.data_driven_control import DataDrivenController
        from pydaq.pid_control import PIDControl

        pid = PIDControl(1.0, 0.1, 0.01, period=ts)
        dd = DataDrivenController([1.0, 0.1, 0.01], [([1], [1]), ([1], [1, -0.9]), ([1, -1], [1])])
    ser.reset_input_buffer()
    parser = negotiate_timing(ser, channels)
    clock = BoardTime(parser, channels, ts)
    enable(ser, clock)
    if not hasattr(parser, "schedule"):
        raise BenchmarkError("Firmware scheduling unavailable")
    load = ControlLoad(len(channels))
    times = []
    try:
        for _ in range(max(10, round(duration / ts))):
            if stop.is_set():
                break
            _, frames = poll(ser, parser, encode_poll(channels))
            times.append(clock.extend(frames)[0])
            readings = [frames[0].values[ch] for ch in channels]
            load(readings)
            if metrics is not None:
                _, error = pid.update(readings[0])
                dd.update(error)
            actuate(ser, clock, f"W:{pin}:0\n")
    finally:
        if not getattr(ser, "pydaq4", False):
            ser.write(encode_stop())
    if metrics is not None and times:
        host = np.asarray(clock.host_events)
        actions = np.asarray(clock.events)[:, 1]
        delays = actions - np.asarray(times) * 1e6
        host_delays = (host[:, 4] - host[:, 0]) * 1e6
        spread = max(delays.max() - np.median(delays), host_delays.max() - np.median(host_delays))
        span = (
            np.asarray(clock.ticks[channels[-1]]) - np.asarray(clock.ticks[channels[0]])
        ) * clock.tick_us
        metrics.update(
            action_us=float(np.percentile(delays, 99)),
            latency_spread_us=float(spread),
            scan_span_us=float(np.percentile(span, 99)),
            compute_us=float(np.percentile(host[:, 2] - host[:, 1], 99) * 1e6),
            ack_us=float(np.percentile(host[:, 4] - host[:, 3], 99) * 1e6),
            baud=parser.baud,
        )
    return "Arduino periodic ADC + confirmed PWM", times


def _ni_trial(names, output, ts, duration, stop):
    from .nidaq_timing import NITiming

    clock = NITiming(names[0].split("/")[0], ts, names)
    with nidaqmx.Task() as ai, nidaqmx.Task() as ao:
        ai.ai_channels.add_ai_voltage_chan(",".join(names))
        ao.ao_channels.add_ao_voltage_chan(output, min_val=0.0, max_val=5.0)
        io = SingleSampleIO(ai, len(names), ao, clock=clock)
        if not io.hardware:
            raise RuntimeError(clock.fallback)
        load = ControlLoad(len(names))
        times = []
        try:
            for _ in range(max(10, round(duration / ts))):
                if stop.is_set():
                    break
                io.write(load(io.read()))
                times.append(io.read_time)
        finally:
            if clock.strategy == "A":
                io.pause()
    return f"{clock.strategy} — {clock.source}, {clock.output_source}", times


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
            return StreamResult(
                tuple(checks),
                ts=1 / result.rate_hz,
                limit=first_limit
                if len(checks) == 1
                else ("verified rate" if first_limit == "timed stream" else "this computer"),
            )
    return StreamResult(tuple(checks), ts=None, limit=None)


def _longer_periods(first, count):
    periods = [first]
    while len(periods) < count:
        periods.append(nice_period(periods[-1] * 1.01))
    return periods


def _arduino_stream(ser, channels, period, duration_s, stop_event):
    period_us = round(period * 1e6)
    rate = 1e6 / period_us
    expected = max(2, round(rate * duration_s))
    parser = negotiate_timing(ser, channels)
    frame_len = parser.size
    received, arrivals = 0, []
    ticks = []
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
            frames = parser.feed(raw)
            received += len(frames)
            ticks.extend(min(f.times) for f in frames)
            arrivals.append((time.perf_counter(), received))
    finally:
        ser.write(encode_stop())
        time.sleep(0.05)  # frames still on the USB cable would look like losses at the next period
    dt = np.diff(ticks)
    actual = 1e6 / dt.mean() if dt.size else None
    error = ""
    if parser.rejected or parser.overflow or parser.late_outputs:
        error = "Invalid Arduino frames or output queue"
    elif actual is None or abs(actual / rate - 1) > 0.01:
        error = "Board rate outside 1% tolerance"
    elif np.any(np.abs(dt - period_us) > max(16, period_us * 0.1)):
        error = "Irregular sampling"
    return StreamCheck(
        rate_hz=rate,
        expected=expected,
        received=received,
        lost=parser.dropped_frames,
        corrupted=parser.checksum_errors,
        measured_hz=actual,
        host_hz=measured_rate(arrivals),
        error=error,
        p99_us=float(np.percentile(dt, 99)) if dt.size else None,
        max_us=float(dt.max()) if dt.size else None,
    )


def _arduino_cycle(ser, channels, pin):
    parser = negotiate_timing(ser, channels, pins=[pin])
    frame_len = parser.size
    load = ControlLoad(len(channels))

    def cycle():
        _, frames = poll(ser, parser, encode_poll(channels, {pin: 0}), frame_len)
        if not frames:
            raise TimeoutError("The Arduino stopped answering.")
        volts = frames[-1][1]
        u = load([volts[ch] for ch in channels])
        int(
            np.clip(u[0] / 5 * 255, 0, 255)
        )  # include conversion cost, keep the physical output low

    return cycle


def benchmark_arduino(
    port, n_inputs, stop_event, log, stream_s=1.0, probe_s=2.0, check_s=2.0, pin=9
):
    """Benchmark inputs A0..A(n-1) and output ``pin``, which is held at 0. Returns None if cancelled."""
    channels = list(range(n_inputs))
    try:
        ser = serial.Serial(port, BAUD_RATE_V2, timeout=0.05)
    except serial.SerialException as err:
        raise BenchmarkError(f"It was not possible to open {port}: {err}") from err
    try:
        if not verify_firmware_v2(ser):
            raise FirmwareRequired(port, FIRMWARE_MISSING.removeprefix("[PYDAQ] "))
        if stop_event.is_set():
            return None
        try:
            board = negotiate_timing(ser, channels).board
        except LinkError:
            raise
        except RuntimeError as err:
            if getattr(ser, "pydaq4", False):
                # The version check succeeded. A failed clock calibration needs no upload.
                raise
            raise FirmwareRequired(port, str(err)) from err
        profiles = comparison = step_profiles = identification_profiles = ()
        if getattr(ser, "pydaq4", False):
            from .arduino_benchmark import acquisition, compare_clocks, feedback

            log("Comparing ADC clocks at a fixed scan rate...")
            comparison = compare_clocks(ser, channels, stop_event)
            profiles = acquisition(ser, channels, stop_event, log, stream_s)
            if not profiles:
                return None
            stream = profiles[0].stream
            from .arduino_blocks import supports_excitation

            if supports_excitation(ser):
                step_profiles = acquisition(
                    ser, channels, stop_event, log, stream_s, workload="Step Response", pin=pin
                )
                if not step_profiles:
                    return None
                identification_profiles = acquisition(
                    ser,
                    channels[:1],
                    stop_event,
                    log,
                    stream_s,
                    workload="System Identification",
                    pin=pin,
                )
                if not identification_profiles:
                    return None
        else:
            periods = _longer_periods(
                min_stream_period_us(n_inputs, board=board) * 1e-6, STREAM_TRIES
            )
            stream = _stream_ladder(
                lambda period: _arduino_stream(ser, channels, period, stream_s, stop_event),
                periods,
                stop_event,
                log,
                first_limit="timed stream",
            )
        if stream is None:
            return None
        ser.reset_input_buffer()
        log("Control: measuring the round trip...")
        control = benchmark_control(
            _arduino_cycle(ser, channels, pin), stop_event, probe_s, check_s
        )
        if control is None:
            return None
        from .arduino_schedule import supported

        mode = "Host paced"
        calibrated = False
        if profiles:
            mode = "Arduino periodic ADC + confirmed PWM · PYDAQ4"
            control = feedback(ser, channels, pin, control, stop_event, log, check_s)
            if control is None:
                return None
            from .arduino_calibration import save, settings

            for workload, inputs, outputs, results in (
                ("acquisition", channels, [], profiles),
                ("X1 digital step", channels, [pin], step_profiles),
                ("X1 binary identification", channels[:1], [pin], identification_profiles),
            ):
                for profile in results:
                    config = settings(
                        ser, board, inputs, outputs, profile.baud, profile.name, workload
                    )
                    peak = round(1e6 / profile.peak_hz) if profile.peak_hz else None
                    safe = round(1e6 / profile.recommended_hz) if profile.recommended_hz else None
                    calibrated |= save(config, peak, safe)
            config = settings(
                ser,
                board,
                channels,
                [pin],
                getattr(ser, "control_baud", None),
                "control",
                "combined feedback",
            )
            calibrated |= save(
                config,
                round(control.ts * 1e6) if control.ts else None,
                round(control.recommended_s * 1e6) if control.recommended_s else None,
            )
        elif supported(ser, [pin]):
            log("Checking scheduled Arduino feedback...")
            control, mode = verify_feedback(
                control,
                lambda t: _scheduled_trial(ser, channels, pin, t, check_s, stop_event),
                stop_event,
            )
            if control is None:
                return None
        return BenchmarkResult(
            timing=mode,
            board=f"Arduino {board} on {port}" if profiles else f"Arduino on {port}",
            step_profiles=step_profiles,
            identification_profiles=identification_profiles,
            profiles=profiles,
            calibrated=calibrated,
            comparison=comparison,
            tick_us=getattr(ser, "tick_us", 1.0),
            inputs=tuple(f"A{ch}" for ch in channels),
            output=f"D{pin}",
            stream=stream,
            control=control,
        )
    except RuntimeError as err:
        raise BenchmarkError(str(err)) from err
    finally:
        try:
            ser.write(encode_stop())
        except Exception:
            pass
        ser.close()


def _driver_rate(device, name):
    try:
        return float(getattr(device, name))
    except Exception:  # the property is missing, or the driver refuses it for this device
        return None


def _nidaq_max_rate(device, n_inputs):
    """Fastest rate per input that the device samples, or None if the driver does not say."""
    single = _driver_rate(device, "ai_max_single_chan_rate")
    multi = _driver_rate(device, "ai_max_multi_chan_rate")
    if n_inputs > 1 and multi is not None:
        return min(single or multi, multi / n_inputs)
    return single


def _close(task):
    if task is not None:
        try:
            task.close()
        except Exception:
            pass


def _nidaq_stream(names, period, duration_s, stop_event):
    rate = round(1 / period, 6)  # 1 / (1 / 25000) is not exactly 25000
    expected = max(2, round(rate * duration_s))
    received, arrivals, task = 0, [], None
    try:
        task = nidaqmx.Task()
        task.ai_channels.add_ai_voltage_chan(",".join(names))
        if not configure_ai_continuous(task, fs=rate):
            return StreamCheck(
                rate_hz=rate, expected=expected, received=0, error="The device refused this rate."
            )
        task.start()
        rate = float(task.timing.samp_clk_rate)
        expected = max(2, round(rate * duration_s))
        deadline = time.perf_counter() + 1.5 * duration_s + 0.2
        while received < expected and time.perf_counter() < deadline:
            if stop_event.is_set():
                return None
            chunk = compute_chunk_size(rate, chunk_s=0.03, remaining=expected - received)
            count = read_ai_chunk(task, chunk, len(names)).shape[1]
            received += count
            offset = task.in_stream.curr_read_pos - received
            if not count or offset:
                return StreamCheck(
                    rate_hz=rate,
                    expected=expected,
                    received=received,
                    lost=max(0, offset),
                    error="Discontinuous DAQmx sample positions.",
                )
            arrivals.append((time.perf_counter(), received))
    except (
        DaqError
    ) as err:  # for example, the buffer overflowed because this computer did not keep up
        return StreamCheck(
            rate_hz=rate,
            expected=expected,
            received=received,
            measured_hz=measured_rate(arrivals),
            error=str(err),
        )
    finally:
        _close(task)
    return StreamCheck(
        rate_hz=rate, expected=expected, received=received, measured_hz=measured_rate(arrivals)
    )


def _nidaq_control(names, output, stop_event, probe_s, check_s):
    task = task_ao = None
    try:
        task = nidaqmx.Task()
        task.ai_channels.add_ai_voltage_chan(",".join(names))
        if output is not None:
            task_ao = nidaqmx.Task()
            task_ao.ao_channels.add_ao_voltage_chan(output, min_val=0.0, max_val=5.0)
        io = SingleSampleIO(task, len(names), task_ao)
        load = ControlLoad(len(names))

        def cycle():
            u = load(io.read())
            if task_ao is not None:
                io.write(u)

        return benchmark_control(cycle, stop_event, probe_s, check_s)
    finally:
        _close(task_ao)
        _close(task)


def benchmark_nidaq(channel, n_inputs, stop_event, log, stream_s=1.0, probe_s=2.0, check_s=2.0):
    """Benchmark ``n_inputs`` inputs from ``channel`` and the first analog output, held at 0 V.

    Returns None if cancelled.
    """
    if not is_nidaq_available():
        raise BenchmarkError("NI-DAQmx driver not found. Install it from ni.com.")
    device_name = channel.split("/")[0]
    device = next((dev for dev in System.local().devices if dev.name == device_name), None)
    if device is None:
        raise BenchmarkError(f"{device_name} is not connected.")
    physical = [chan.name for chan in device.ai_physical_chans]
    first = physical.index(channel) if channel in physical else 0
    names = physical[first : first + n_inputs]
    if len(names) < n_inputs:
        raise BenchmarkError(
            f"{device_name} has {len(names)} inputs from {channel}, not {n_inputs}."
        )
    outputs = [chan.name for chan in device.ao_physical_chans]
    output = outputs[0] if outputs else None

    max_rate = _nidaq_max_rate(device, n_inputs)
    periods = _longer_periods(1 / (max_rate or NIDAQ_GUESSED_RATE), STREAM_TRIES)
    stream = _stream_ladder(
        lambda period: _nidaq_stream(names, period, stream_s, stop_event),
        periods,
        stop_event,
        log,
        first_limit="board" if max_rate else "fastest rate tried",
    )
    if stream is None:
        return None
    log("Control: measuring the round trip...")
    control = _nidaq_control(names, output, stop_event, probe_s, check_s)
    if control is None:
        return None
    mode = "Host paced"
    if output and getattr(device, "ai_samp_modes", None):
        log("Checking clocked NI feedback...")
        checked, label = verify_feedback(
            control, lambda t: _ni_trial(names, output, t, check_s, stop_event), stop_event
        )
        if checked is None:
            return None
        if checked.ts:
            control, mode = checked, label
        else:
            mode = "Host probe only, clock check failed"
            control = checked
    return BenchmarkResult(
        timing=mode,
        board=f"{device.product_type} ({device_name})"
        + (" [simulated]" if device.is_simulated else ""),
        inputs=tuple(names),
        output=output,
        stream=stream,
        control=control,
    )
