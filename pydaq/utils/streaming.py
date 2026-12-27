"""Pure-Python streaming primitives for high-rate acquisition and real-time plotting.

This module intentionally has zero Qt or pyqtgraph imports so ``pydaq.utils``
remains lightweight and importable in headless/script environments without GUI
dependencies.
"""

from __future__ import annotations

import threading
import time
import warnings
from collections.abc import Callable, Mapping, Sequence

import numpy as np
from scipy.signal import lfilter

from pydaq.utils.timing import precise_sleep_until


class GrowableChannelBuffer:
    """Thread-safe, pre-allocated NumPy buffer for time + multi-channel streams.

    Supports both single-sample appends (closed-loop / legacy software pacing)
    and vectorized chunk appends (hardware-timed NI-DAQ and Arduino v2 streams)
    with amortized O(1) geometric growth.
    """

    def __init__(self, channels: Sequence[str], initial_capacity: int = 1024) -> None:
        self._channels: tuple[str, ...] = tuple(channels)
        self._initial_capacity = max(16, int(initial_capacity))
        self._lock = threading.Lock()
        self._capacity = self._initial_capacity
        self._count = 0
        self._version = 0
        self._time = np.empty(self._capacity, dtype=np.float64)
        self._data: dict[str, np.ndarray] = {
            ch: np.empty(self._capacity, dtype=np.float64) for ch in self._channels
        }

    @property
    def channels(self) -> tuple[str, ...]:
        return self._channels

    @property
    def count(self) -> int:
        with self._lock:
            return self._count

    @property
    def version(self) -> int:
        with self._lock:
            return self._version

    def _ensure_capacity(self, needed: int) -> None:
        if needed <= self._capacity:
            return
        new_cap = self._capacity
        while new_cap < needed:
            new_cap *= 2
        new_time = np.empty(new_cap, dtype=np.float64)
        new_time[: self._count] = self._time[: self._count]
        self._time = new_time
        for ch in self._channels:
            new_arr = np.empty(new_cap, dtype=np.float64)
            new_arr[: self._count] = self._data[ch][: self._count]
            self._data[ch] = new_arr
        self._capacity = new_cap

    def append_sample(self, timestamp: float, values: Mapping[str, float]) -> None:
        """Append one sample across all channels."""
        with self._lock:
            idx = self._count
            self._ensure_capacity(idx + 1)
            self._time[idx] = float(timestamp)
            for ch in self._channels:
                self._data[ch][idx] = float(values[ch])
            self._count = idx + 1
            self._version += 1

    def append_chunk(
        self,
        timestamps: Sequence[float] | np.ndarray,
        values: Mapping[str, Sequence[float] | np.ndarray],
    ) -> None:
        """Append a vectorized chunk of samples across all channels."""
        t_arr = np.asarray(timestamps, dtype=np.float64).ravel()
        n = t_arr.size
        if n == 0:
            return
        ch_arrays: dict[str, np.ndarray] = {}
        for ch in self._channels:
            arr = np.asarray(values[ch], dtype=np.float64).ravel()
            if arr.size != n:
                raise ValueError(
                    f"[PYDAQ] Chunk length mismatch for channel {ch!r}: "
                    f"expected {n}, got {arr.size}."
                )
            ch_arrays[ch] = arr

        with self._lock:
            start = self._count
            end = start + n
            self._ensure_capacity(end)
            self._time[start:end] = t_arr
            for ch in self._channels:
                self._data[ch][start:end] = ch_arrays[ch]
            self._count = end
            self._version += 1

    def clear(self) -> None:
        """Reset sample count to zero while keeping allocated storage."""
        with self._lock:
            self._count = 0
            self._version += 1

    def snapshot(self, selection=None) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        """Return a thread-safe copy of the valid time and channel slices."""
        if selection is None:
            selection = slice(None)
        with self._lock:
            n = self._count
            t_copy = self._time[:n][selection].copy()
            d_copy = {ch: self._data[ch][:n][selection].copy() for ch in self._channels}
            return t_copy, d_copy

    def to_lists(self) -> tuple[list[float], dict[str, list[float]]]:
        """Export ``(time_list, {ch: list})`` for legacy 1D-time APIs."""
        t_arr, d_map = self.snapshot()
        return t_arr.tolist(), {ch: arr.tolist() for ch, arr in d_map.items()}

    def to_dict_lists(self) -> tuple[dict[str, list[float]], dict[str, list[float]]]:
        """Export ``({ch: time_list}, {ch: data_list})`` for legacy per-channel APIs."""
        t_arr, d_map = self.snapshot()
        t_list = t_arr.tolist()
        return (
            {ch: list(t_list) for ch in self._channels},
            {ch: arr.tolist() for ch, arr in d_map.items()},
        )


class StatefulDigitalFilter:
    """O(chunk) streaming digital filter preserving ``scipy.signal.lfilter`` state.

    Produces results numerically equivalent (to floating-point precision) to
    running ``scipy.signal.lfilter`` over the entire signal at once, while
    keeping per-update cost constant regardless of session length.
    """

    def __init__(self, filter_coefs) -> None:
        if isinstance(filter_coefs, tuple) and len(filter_coefs) == 2:
            self.b = np.asarray(filter_coefs[0], dtype=np.float64).ravel()
            self.a = np.asarray(filter_coefs[1], dtype=np.float64).ravel()
        else:
            self.b = np.asarray(filter_coefs, dtype=np.float64).ravel()
            self.a = np.array([1.0], dtype=np.float64)
        self._state_len = max(self.a.size, self.b.size) - 1
        self._zi: dict[str, np.ndarray] = {}

    def filter_chunk(self, channel: str, x_chunk: Sequence[float] | np.ndarray) -> np.ndarray:
        """Filter the next contiguous chunk of samples for ``channel``."""
        arr = np.asarray(x_chunk, dtype=np.float64).ravel()
        if arr.size == 0:
            return np.empty(0, dtype=np.float64)
        if self._state_len <= 0:
            return lfilter(self.b, self.a, arr)
        zi = self._zi.get(channel)
        if zi is None:
            zi = np.zeros(self._state_len, dtype=np.float64)
        y_chunk, zf = lfilter(self.b, self.a, arr, zi=zi)
        self._zi[channel] = zf
        return y_chunk

    def reset(self) -> None:
        """Clear saved filter state for all channels."""
        self._zi.clear()


class StopEvent(threading.Event):
    """Stop request that also interrupts the wait between two samples."""

    def sleep(self, seconds: float) -> None:
        """Sleep for ``seconds``, returning early if a stop is requested."""
        precise_sleep_until(time.perf_counter() + seconds, stop_event=self)


class AcquisitionSession:
    """Single-worker producer/consumer orchestrator with cooperative UI pumping.

    Replaces per-sample ``queue.Queue`` loops across PYDAQ's acquisition and
    control modules. The worker writes directly to a ``GrowableChannelBuffer``
    while the main thread renders snapshots at ~30 FPS and keeps Qt events
    responsive even when the sampling period ``Ts`` is large.
    """

    def __init__(
        self,
        worker_fn: Callable[[GrowableChannelBuffer, StopEvent], None],
        plot_mode: str = "no",
        on_plot: Callable[[np.ndarray, dict[str, np.ndarray]], None] | None = None,
        process_events: Callable[[], None] | None = None,
        plot_interval_s: float = 0.033,
        plot_limit: int | None = None,
    ) -> None:
        self._worker_fn = worker_fn
        self.plot_mode = plot_mode
        self._on_plot = on_plot
        self._process_events = process_events
        self.plot_slice = slice(None)
        self._plot_limit = plot_limit
        self._plot_interval_s = max(0.005, float(plot_interval_s))
        self.stop_event = StopEvent()
        self.done_event = threading.Event()
        self.worker_error: BaseException | None = None

    def request_stop(self) -> None:
        """Signal the worker and UI loop to stop immediately."""
        self.stop_event.set()

    def run(self, buffer: GrowableChannelBuffer) -> None:
        """Start the worker thread, pump real-time plots if requested, and join."""
        self.done_event.clear()
        self.worker_error = None

        def draw():
            if self._plot_limit:
                count = buffer.count
                stride = max(1, (count + self._plot_limit - 1) // self._plot_limit)
                self.plot_slice = slice((count - 1) % stride, count, stride)
            self._on_plot(*buffer.snapshot(self.plot_slice))

        def _target() -> None:
            try:
                self._worker_fn(buffer, self.stop_event)
            except BaseException as exc:
                self.worker_error = exc
            finally:
                self.done_event.set()

        worker = threading.Thread(target=_target, daemon=True)
        worker.start()

        last_version = -1
        last_draw = 0.0

        try:
            if self.plot_mode == "realtime" and (
                self._on_plot is not None or self._process_events is not None
            ):
                while not self.stop_event.is_set() and not self.done_event.is_set():
                    ver = buffer.version
                    if self._on_plot is not None and ver != last_version and buffer.count > 0:
                        now = time.monotonic()
                        if last_draw == 0.0 or (now - last_draw) >= self._plot_interval_s:
                            draw()
                            last_version = ver
                            last_draw = now
                    # A plot callback can close the window and request shutdown synchronously.
                    if self.stop_event.is_set():
                        break
                    if self._process_events is not None:
                        self._process_events()
                    if not self.stop_event.is_set():
                        self.done_event.wait(timeout=0.015)
        except BaseException:
            self.request_stop()
            raise
        finally:
            worker.join()
        if self.worker_error is not None:
            warnings.warn(
                "[PYDAQ] The session stopped because of an unexpected error. "
                f"Details: {type(self.worker_error).__name__}: {self.worker_error}",
                stacklevel=2,
            )

        if (
            self.plot_mode == "realtime"
            and self._on_plot is not None
            and not self.stop_event.is_set()
            and buffer.version != last_version
            and buffer.count > 0
        ):
            draw()


class BoardTime:
    """One origin for the scan, independent measured clocks for each ADC channel."""

    def __init__(self, parser, channels, requested, period=None):
        from array import array

        self.parser = parser
        self.tick_us = getattr(parser, "tick_us", 1.0)
        self.requested = requested
        self.period = period
        self.ticks = {ch: array("q") for ch in channels}
        self.complete = self.regular = self.confirmed = True
        self.events = []
        self.actions = array("q")
        self.indices = array("q")
        self.first_pair = 1
        self.overruns = 0

    @property
    def valid(self):
        p = self.parser
        return (
            self.complete
            and self.regular
            and self.confirmed
            and not (
                p.dropped_frames
                or p.checksum_errors
                or p.rejected
                or p.late_outputs
                or p.overflow
                or p.timeouts
            )
        )

    def extend(self, frames):
        for f in frames:
            if len(f.times) != len(self.ticks):
                raise ValueError("Missing ADC timestamp")
            for column, tick in zip(self.ticks.values(), f.times):
                if column and tick <= column[-1]:
                    raise ValueError("Non-increasing ADC clock")
                if (
                    column
                    and self.period
                    and abs(tick - column[-1] - self.period) > max(16, self.period * 0.1)
                ):
                    self.regular = False
                column.append(tick)
            if f.applied is not None and (not self.events or self.events[-1][0] != f.applied):
                self.events.append((f.applied, f.applied_us * self.tick_us))
        return np.array([min(f.times) for f in frames], dtype=float) * self.tick_us / 1e6

    def excitation(self, frames, waveform, changes, *, duties=None):
        """Resolve the command in force at each ADC scan, even across lost frames."""
        if frames and not self.indices:
            self.first_pair = int(frames[0].seq == 0)
        times = self.extend(frames)
        for frame in frames:
            index = frame.applied
            if index is None or index not in changes or index >= frame.seq or self.parser.overflow:
                self.confirmed &= frame.seq == 0
                self.indices.append(-1)
                self.actions.append(-1)
            else:
                self.indices.append(index)
                self.actions.append(frame.applied_us)
                if frame.seq - 1 in changes and index != frame.seq - 1:
                    self.confirmed = False
        self.waveform = waveform
        self.duties = duties
        return times

    def pairs(self, count):
        # Keep every measured output after the initial unexcited scan.
        idx = np.asarray(self.indices[:count])[self.first_pair :]
        if self.duties is not None:
            duty = self.duties[idx]
        else:
            duty = np.clip(self.waveform[idx] / 5 * 255, 0, 255).astype(int)
        values = np.where(idx >= 0, duty * 5 / 255, np.nan)
        stamps = np.where(
            idx >= 0,
            np.asarray(self.actions[:count])[self.first_pair :] * self.tick_us / 1e6,
            np.nan,
        )
        return values.tolist(), stamps.tolist()

    def discard_history(self):
        """Keep confirmation of the last edge and the last tick on each channel."""
        for column in self.ticks.values():
            del column[:-1]
        del self.events[:-1]
        del self.indices[:]
        del self.actions[:]

    def columns(self, count, selection=None):
        if selection is not None:
            return {
                ch: np.asarray(v[selection]) * self.tick_us / 1e6 for ch, v in self.ticks.items()
            }
        if any(len(v) < count for v in self.ticks.values()):
            raise ValueError("Missing channel times")
        return {
            ch: (np.asarray(v[:count]) * self.tick_us / 1e6).tolist()
            for ch, v in self.ticks.items()
        }

    def summary(self):
        p = self.parser
        stats = {}
        for ch, ticks in self.ticks.items():
            dt = np.diff(ticks) * self.tick_us
            stats[ch] = (
                dict(
                    zip(
                        ("min", "median", "p99", "max"),
                        np.percentile(dt, [0, 50, 99, 100]).tolist(),
                    )
                )
                if len(dt)
                else {}
            )
        record = dict(
            protocol="PYDAQ3",
            board=p.board,
            session=p.session,
            channels=list(self.ticks),
            unit="s",
            resolution_us=4,
            origin_us=p.origin,
            source="micros before analogRead",
            requested_s=self.requested,
            programmed_us=self.period,
            intervals_us=stats,
            dropped=p.dropped_frames,
            rejected=p.rejected,
            crc_errors=p.checksum_errors,
            timeouts=p.timeouts,
            late=p.late_outputs,
            queue_full=p.overflow,
            pauses=p.pauses,
            complete=self.complete,
            regular=self.regular,
            confirmed=self.confirmed,
            valid=self.valid,
            output_events_us=self.events,
            host_overruns=self.overruns,
        )
        if hasattr(p, "profile"):
            record["adc_profile"] = p.profile
        if hasattr(p, "baud"):
            record.update(
                protocol="PYDAQ4",
                baud=p.baud,
                adc_profile=getattr(p, "profile", "legacy /64"),
                clock_reference="host monotonic via timed echoes",
                tick_us=self.tick_us,
                programmed_ticks=self.period,
                programmed_us=self.period * self.tick_us if self.period else None,
            )
        if getattr(p, "protocol", None) == "PYDAQ4":
            record.update(
                protocol=p.protocol,
                source="Timer1 ADC trigger, verified by block anchors",
                resolution_us=self.tick_us,
                anchor_resolution_us=4 * self.tick_us,
                adc_profile=p.profile,
                channel_spacing_us=p.spacing * self.tick_us,
                baud=p.baud,
                block_scans=p.scans,
                high_water_blocks=p.high_water,
            )
            if p.write_offsets is not None:
                record.update(
                    output_source="Firmware write after last ADC channel",
                    output_resolution_us=self.tick_us,
                )
        if hasattr(self, "host_events"):
            record.update(
                mode="Arduino periodic",
                output_source="confirmed by firmware",
                host_clock="perf_counter seconds, independent of micros",
                host_fields=["received", "calculation_start", "calculation_end", "command", "ack"],
                host_events=self.host_events,
                commands_sent=p.commands_sent,
                commands_confirmed=len(self.events),
            )
        if p.round_trips:
            record.update(
                commands_sent=p.commands_sent,
                commands_confirmed=len(self.events),
                round_trip_us=dict(
                    zip(
                        ("median", "p99", "max"),
                        np.percentile(p.round_trips, [50, 99, 100]).tolist(),
                    )
                ),
            )
        return record

    def save(self, path, phase=None):
        from .base import save_timing_json

        record = self.summary()
        save_timing_json(path, record, section=phase)
