"""Bounded search over realizable timer slots, independent of board marketing rates."""

import math
import time
from collections import namedtuple
from dataclasses import dataclass

import numpy as np

from .arduino_blocks import (
    ADC_PROFILES,
    ExcitedBlocks,
    begin_blocks,
    conversion_floor,
    excited_blocks,
    negotiate_link,
    read_blocks,
    stop_trial,
    verify_stream_link,
)
from .arduino_protocol import BAUD_RATE_V2, negotiate_timing
from .benchmark_boards import StreamCheck, StreamResult


def qualify(trial, floor, start, *, control_margin=None):
    """Bracket and bisect integer periods, then independently confirm peak and margin."""

    def check(slot, full=False):
        for _ in range(3 if full else 1):
            passed = trial(slot, full)
            if passed is None:
                raise InterruptedError
            if not passed:
                return False
        return True

    try:
        hi = max(start, floor)
        while not check(hi):
            hi *= 2
            if hi > 10000:
                return None, None
        lo = floor - 1
        while hi > floor:
            faster = max(hi // 2, floor)
            if not check(faster):
                lo = faster
                break
            hi = faster
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if check(mid):
                hi = mid
            else:
                lo = mid
        if control_margin is not None:
            # A quick probe only brackets the full confirmation search.
            if not check(hi, True):
                lo = hi
                for _ in range(8):
                    hi = max(lo + 1, math.ceil(lo * 1.25))
                    if check(hi, True):
                        break
                    lo = hi
                else:
                    return None, None
                while hi - lo > max(1, hi // 100):
                    mid = (hi + lo) // 2
                    if check(mid, True):
                        hi = mid
                    else:
                        lo = mid
        else:
            nearest = hi + 1
            while not check(hi, True):
                hi = nearest if hi < nearest else math.ceil(hi * 1.1)
                if hi > 10000:
                    return None, None
        # Preserve the verified peak even if the independent margin trials fail.
        extra = control_margin() if control_margin is not None else math.ceil(hi * 0.1)
        for _ in range(5):
            if check(hi + extra, True):
                return hi, hi + extra
            extra *= 2
        return hi, None
    except InterruptedError:
        pass
    return None, None


@dataclass(frozen=True)
class Profile:
    name: str
    baud: int | None
    stream: StreamResult
    recommended_hz: float | None
    trial_s: float

    @property
    def peak_hz(self):
        return 1 / self.stream.ts if self.stream.ts else None


def _confirmed_reads(port, parser, stopped):
    """Check the same event history consumed by the experiment, including refills."""
    empty = 0
    while not stopped():
        frames = parser.read(port)
        if not frames:
            empty += 1
            if empty >= 5:
                raise TimeoutError("No confirmed excitation blocks")
            continue
        empty = 0
        for f in frames:
            expected = (parser.total if f.seq > parser.total else 0) if parser.sparse else f.seq - 1
            if f.seq and f.applied != expected:
                raise RuntimeError("Unconfirmed benchmark output")
        yield frames


def measure(port, parser, duration, stop):
    rate = 1e6 / (parser.period * parser.tick_us)
    expected = max(5 * parser.scans, math.ceil(duration * rate))
    start = time.perf_counter()
    arrivals = []
    reader = _confirmed_reads if isinstance(parser, ExcitedBlocks) else read_blocks
    for _ in reader(port, parser, stop.is_set):
        now = time.perf_counter()
        arrivals.append((parser.frames_received, now - start))
        if parser.frames_received >= expected or now - start > duration * 2 + 0.3:
            break
    if stop.is_set():
        return None
    anchors = np.asarray(parser.anchors, dtype=np.int64)
    if len(anchors) < 2 or len(arrivals) < 2:
        return StreamCheck(rate, expected, parser.frames_received, error="Too few hardware anchors")
    scans, ticks, queue = anchors.T
    errors = np.abs(np.diff(ticks) - np.diff(scans) * parser.period) * parser.tick_us
    adc = (scans[-1] - scans[0]) * 1e6 / (ticks[-1] - ticks[0])
    adc /= parser.tick_us
    # Fit delivery over complete blocks. Startup latency belongs to the intercept.
    counts, seconds = np.asarray(arrivals).T
    host = 1 / max(1e-12, np.polyfit(counts, seconds, 1)[0])
    error = ""
    if abs(adc / rate - 1) > 0.01:
        error = "ADC rate outside 1% tolerance"
    elif host < rate * 0.99:
        error = "Host delivery below 99% of the requested rate"
    elif errors.max() > 8:
        error = "Trigger anchor jitter"
    elif parser.high_water >= (15 if parser.board.startswith("MEGA") else 3):
        error = "Ring saturated"
    elif (
        len(queue) >= 8
        and np.mean(queue[-len(queue) // 4 :]) - np.mean(queue[: len(queue) // 4]) > 0.5
    ):
        error = "Growing buffer backlog"
    return StreamCheck(
        rate,
        expected,
        parser.frames_received,
        measured_hz=adc,
        host_hz=host,
        error=error,
        p99_us=float(np.percentile(errors, 99)),
        max_us=float(errors.max()),
        mean_us=float(errors.mean()),
        high_water=parser.high_water,
    )


ClockRow = namedtuple("ClockRow", "khz pin mean sd rails")


def compare_clocks(port, channels, stop):
    """Use the same scan period for all four clocks. Report variation in ADC codes."""
    verify_stream_link(port, channels[0], stop.is_set)
    results = []
    divider = 7
    while divider >= 4:
        if stop.is_set():
            break
        frequency = 16000 >> divider
        baud = None
        try:
            session = negotiate_timing(port, channels)
            baud = negotiate_link(port, session)
            parser = begin_blocks(
                port,
                session,
                channels,
                500 * len(channels),
                "comparison",
                baud,
                divider=divider,
                vref=1023,
            )
            chunks = []
            for _, values in read_blocks(port, parser, stop.is_set):
                chunks.append(values)
                if parser.frames_received >= 128:
                    break
            if stop.is_set():
                break
            data = np.concatenate(chunks)[:128]
            for pin, x in zip(parser.order, data.T):
                rails = float(np.mean((x == 0) | (x == 1023)))
                results.append(ClockRow(frequency, pin, float(x.mean()), float(x.std()), rails))
        except (RuntimeError, TimeoutError, ValueError):
            if baud and baud > BAUD_RATE_V2:
                port.link_ceiling = baud // 2
                continue
        finally:
            stop_trial(port)
        divider -= 1
    return tuple(results)


def acquisition(port, channels, stop, log, duration, *, workload="Acquisition", pin=9):
    from .streaming import BoardTime

    profiles = []
    width = len(channels)
    scale = port.tick_us
    for name, divider in ADC_PROFILES.items():
        checks = []
        baud = None

        def trial(slot, full, _name=name, _checks=checks):
            nonlocal baud
            if stop.is_set():
                return None
            period = slot * width
            log(
                f"{workload} · {_name} · {1e6 / (period * scale):.1f} Hz"
                + (" · confirming" if full else "")
            )
            try:
                session = (
                    negotiate_timing(port, channels, pins=[pin])
                    if workload != "Acquisition"
                    else negotiate_timing(port, channels)
                )
                baud = negotiate_link(port, session)
                if workload == "Acquisition":
                    parser = begin_blocks(port, session, channels, period, _name, baud)
                else:
                    session.baud = baud
                    clock = BoardTime(session, channels, period * scale / 1e6, period)
                    parser = excited_blocks(port, clock, [pin], _name, pwm=False)
                    if parser is None:
                        raise ValueError("Excitation blocks unavailable")
                    if workload == "Step Response":
                        parser.start(port, 0, 0, parser.scans)
                    else:
                        parser.start(
                            port, 0, 0, 0xFFFFFFFF, duties=np.zeros(1, dtype=int), benchmark=True
                        )
                result = measure(port, parser, duration if full else min(0.15, duration), stop)
            except (RuntimeError, TimeoutError, ValueError) as exc:
                result = StreamCheck(1e6 / (period * scale), 1, 0, error=str(exc))
            finally:
                stop_trial(port)
            if result is None:
                return None
            _checks.append(result)
            return result.ok

        peak, safe = qualify(trial, conversion_floor(divider), 500)
        if stop.is_set():
            return ()
        stream = StreamResult(
            tuple(checks),
            peak * width * scale / 1e6 if peak else None,
            "highest tested" if peak == conversion_floor(divider) else "verified rate",
        )
        profiles.append(
            Profile(name, baud, stream, 1e6 / (safe * width * scale) if safe else None, duration)
        )
    return tuple(profiles)


def feedback(port, channels, pin, base, stop, log, duration):
    """Test compact commands at real cycle deadlines, including the Python workload."""
    from .benchmark import ControlResult, PeriodCheck
    from .benchmark_boards import _scheduled_trial

    checks = []

    def margin_ticks():
        # Reproduce the largest observed latency excursion plus scan jitter.
        return max(
            1, math.ceil(max(c.latency_spread_us + c.jitter * 1e6 for c in checks if c.ok) / 4)
        )

    def trial(period, full):
        if stop.is_set():
            return None
        log(f"Control · {period} µs" + (" · confirming" if full else ""))
        ts = period / 1e6
        jitter = 0.0
        cycles = 0
        metrics = {}
        error = ""
        try:
            _, times = _scheduled_trial(
                port, channels, pin, ts, duration if full else min(duration, 0.15), stop, metrics
            )
            if stop.is_set():
                return None
            cycles = len(times)
            errors = np.abs(np.diff(times) - ts)
            jitter = float(np.percentile(errors, 99))
            ok = (
                errors.max() <= max(16e-6, ts * 0.1)
                and abs(np.mean(np.diff(times)) / ts - 1) <= 0.01
            )
            metrics["measured_hz"] = 1 / np.mean(np.diff(times))
            if not ok:
                error = "Irregular feedback clock"
        except (RuntimeError, TimeoutError, ValueError) as exc:
            error = str(exc)
            ok = False
        finally:
            stop_trial(port)
        checks.append(PeriodCheck(ts, cycles, 0.0 if ok else 1.0, jitter, error=error, **metrics))
        return ok

    # Search timer ticks, with a 4 µs resolution on the 16 MHz AVR.
    peak, safe = qualify(
        lambda ticks, full: trial(ticks * 4, full), 25, 1250, control_margin=margin_ticks
    )
    if stop.is_set():
        return None
    return ControlResult(
        base.round_trip,
        tuple(checks),
        safe * 4 / 1e6 if safe else None,
        peak * 4 / 1e6 if peak else None,
        adaptive=True,
    )
