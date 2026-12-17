"""Pure-Python streaming primitives for high-rate acquisition and real-time plotting.

This module intentionally has zero Qt or pyqtgraph imports so ``pydaq.utils``
remains lightweight and importable in headless/script environments without GUI
dependencies.
"""

from __future__ import annotations

import threading
import time
import warnings
from typing import Callable, Mapping, Sequence

import numpy as np
from scipy.signal import lfilter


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

    def snapshot(self) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        """Return a thread-safe copy of the valid time and channel slices."""
        with self._lock:
            n = self._count
            t_copy = self._time[:n].copy()
            d_copy = {ch: self._data[ch][:n].copy() for ch in self._channels}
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

    def filter_chunk(
        self, channel: str, x_chunk: Sequence[float] | np.ndarray
    ) -> np.ndarray:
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

    _FINAL_SLEEP_S = 0.03

    def sleep(self, seconds: float) -> None:
        """Sleep for ``seconds``, returning early if a stop is requested.

        ``Event.wait`` is coarse on Windows (about 16 ms), so the last part of the
        wait uses ``time.sleep`` to keep the sampling period accurate.
        """
        deadline = time.perf_counter() + seconds
        if seconds > self._FINAL_SLEEP_S and self.wait(seconds - self._FINAL_SLEEP_S):
            return
        remaining = deadline - time.perf_counter()
        if remaining > 0:
            time.sleep(remaining)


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
    ) -> None:
        self._worker_fn = worker_fn
        self.plot_mode = plot_mode
        self._on_plot = on_plot
        self._process_events = process_events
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

        if self.plot_mode == "realtime" and self._on_plot is not None:
            while not self.stop_event.is_set() and not self.done_event.is_set():
                ver = buffer.version
                if ver != last_version and buffer.count > 0:
                    now = time.monotonic()
                    if last_draw == 0.0 or (now - last_draw) >= self._plot_interval_s:
                        t_snap, d_snap = buffer.snapshot()
                        self._on_plot(t_snap, d_snap)
                        last_version = ver
                        last_draw = now
                if self._process_events is not None:
                    self._process_events()
                if not self.stop_event.is_set():
                    self.done_event.wait(timeout=0.015)

        worker.join()
        if self.worker_error is not None:
            warnings.warn(
                "[PYDAQ] The session stopped because of an unexpected error. "
                f"Details: {type(self.worker_error).__name__}: {self.worker_error}"
            )

        if (
            self.plot_mode == "realtime"
            and self._on_plot is not None
            and not self.stop_event.is_set()
            and buffer.version != last_version
            and buffer.count > 0
        ):
            t_snap, d_snap = buffer.snapshot()
            self._on_plot(t_snap, d_snap)
