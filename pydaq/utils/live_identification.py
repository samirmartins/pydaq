"""Continuous excitation and disk-backed sample history for identification."""

from concurrent.futures import ThreadPoolExecutor
from copy import copy, deepcopy
from dataclasses import dataclass
from datetime import datetime
from itertools import count
from tempfile import TemporaryFile
from threading import Lock
from time import monotonic

import numpy as np

from .excitation import excitation_split
from .identification import IdentificationFit, IdentificationRecord


class LiveExcitation:
    """Repeat a complete, deterministic waveform without resetting its phase."""

    def __init__(self, values, period, block_samples, *, arduino=False, effective=None):
        self.values = np.asarray(values, dtype=np.float64)
        self.values.setflags(write=False)
        self.period = period
        self.block_samples = block_samples
        self.effective = effective or {}
        self.duty = np.floor(self.values / 5 * 255).astype(int) if arduino else None
        if self.duty is not None and np.ptp(self.duty) == 0:
            raise ValueError("The live excitation must vary after PWM quantization.")

    def __getitem__(self, sample):
        return self.values[sample % len(self.values)]

    def __contains__(self, sample):
        length = len(self.values)
        return sample == 0 or self.duty[sample % length] != self.duty[(sample - 1) % length]

    def scheduled_changes(self, pin):
        duty = self.duty
        yield 0, {pin: int(duty[0])}
        edges = np.flatnonzero(duty != np.roll(duty, 1))
        for offset in count(0, len(duty)):
            for edge in edges:
                if offset or edge:
                    yield offset + int(edge), {pin: int(duty[edge])}


class LiveHistory:
    """Keep a stable, append-only sample history while acquisition is running."""

    def __init__(self):
        self._file = TemporaryFile(prefix="pydaq-live-", buffering=0)
        self._lock = Lock()
        self._count = 0

    @property
    def count(self):
        with self._lock:
            return self._count

    version = count

    def append_sample(self, timestamp, channels, *, write_time=np.nan):
        self.append_chunk(
            [timestamp],
            {name: [value] for name, value in channels.items()},
            write_times=[write_time],
        )

    def append_chunk(self, timestamps, channels, *, write_times=None):
        stamps = np.asarray(timestamps, dtype=np.float64)
        if write_times is None:
            writes = np.full(len(stamps), np.nan, dtype=np.float64)
        else:
            writes = np.asarray(write_times, dtype=np.float64)
        chunk = np.column_stack((stamps, channels["inp"], channels["out"], writes)).astype(
            np.float64, copy=False
        )
        if not len(chunk):
            return
        data = chunk.tobytes()
        with self._lock:
            self._file.seek(self._count * 32)
            if self._file.write(data) != len(data):
                raise OSError("Incomplete write to the live identification sample history.")
            self._count += len(chunk)

    def _read_rows(self, selection=None):
        if selection is None:
            selection = slice(None)
        with self._lock:
            length = self._count
            mapped = (
                np.memmap(self._file, dtype=np.float64, mode="r", shape=(length, 4))
                if length
                else np.empty((0, 4))
            )
        samples = np.array(mapped[selection], copy=True)
        samples.setflags(write=False)
        return samples

    def snapshot(self, selection=None):
        samples = self._read_rows(selection)
        return samples[:, 0], {"inp": samples[:, 1], "out": samples[:, 2]}

    def snapshot_with_write_times(self, selection=None):
        samples = self._read_rows(selection)
        return samples[:, 0], {"inp": samples[:, 1], "out": samples[:, 2]}, samples[:, 3]

    def reader(self):
        """Retain a read-only handle for a result window after acquisition stops."""
        import os

        with self._lock:
            reader = copy(self)
            reader._file = os.fdopen(os.dup(self._file.fileno()), "rb", buffering=0)
        return reader

    def close(self):
        self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def live_record(history, count, period, *, window, percent, warmup=0, block_samples=None, phase=0):
    """Take an immutable chronological snapshot of the requested model window."""
    end = count - (count + phase) % block_samples if block_samples else count
    start = warmup if window is None else max(warmup, end - window)
    if block_samples:
        start += (-start - phase) % block_samples
        if end - start < 2 * block_samples:
            needed = start + 2 * block_samples
            usable = max(0, end - start)
            raise ValueError(
                f"Waiting for two complete excitation blocks "
                f"({usable}/{2 * block_samples} usable samples; needs {needed} total)."
            )
    if end - start < 10:
        raise ValueError("Waiting for enough samples in the selected window (need at least 10).")
    time, data = history.snapshot(slice(start, end))
    if (
        len(time) != end - start
        or not np.all(np.isfinite(time))
        or not np.all(np.abs(np.diff(time) - period) <= max(16e-6, 0.10 * period))
    ):
        raise ValueError("The selected window has incomplete or irregular sample timing.")
    command, response = data["inp"], data["out"]
    split, _ = excitation_split(command, 0, percent, block_samples=block_samples)
    if not np.all(np.isfinite(response)) or any(
        np.ptp(segment) <= 1e-12 for segment in (response[:split], response[split:])
    ):
        raise ValueError("Measured output must vary in both training and validation.")
    return IdentificationRecord(
        command,
        response,
        time,
        0,
        split,
        len(time),
        (period, "live acquisition"),
        None,
        block_samples,
        start,
    )


@dataclass(frozen=True)
class LiveModel:
    record: IdentificationRecord
    fit: IdentificationFit
    settings: dict
    revision: int
    completed_at: datetime


class LiveFitter:
    """One running fit, with only the latest requested configuration retained."""

    def __init__(
        self,
        history,
        fit,
        period,
        *,
        warmup=0,
        block_samples=None,
        phase=0,
        clock=monotonic,
        executor=None,
    ):
        self.history, self.fit, self.period = history, fit, period
        self.warmup, self.block_samples, self.phase = warmup, block_samples, phase
        self.clock = clock
        self.executor = executor if executor is not None else ThreadPoolExecutor(max_workers=1)
        self.future = self.published = None
        self.latest = None
        self.revision = 0
        self.status = "Waiting for usable samples."
        self._last_request = None
        self._next_fit = 0.0
        self._stopped = False

    def configure(self, settings, *, window, percent, cadence):
        if window is not None and (type(window) is not int or window < 10):
            raise ValueError("Use at least ten samples in the live window.")
        if not 0 < percent < 100 or not np.isfinite(cadence) or cadence <= 0:
            raise ValueError(
                "Set a validation share between 0 and 100 and a positive fit interval."
            )
        request = deepcopy(settings), window, percent
        if request != self.latest:
            self.revision += 1
            self.latest = request
            self.status = "Settings pending."
            self._next_fit = 0.0
        self.cadence = cadence

    def tick(self):
        if self._stopped or self.latest is None:
            return self.published
        now = self.clock()
        if self.future is not None and self.future.done():
            if self._last_request[1] == self.revision:
                try:
                    self.published = self.future.result()
                    self.status = "Model updated."
                except Exception as exc:
                    self.status = str(exc) or type(exc).__name__
                self._next_fit = now + max(self.cadence, 2 * (now - self._started))
            self.future = None
        end = self.history.count
        if self.block_samples:
            end -= (end + self.phase) % self.block_samples
        request = end, self.revision
        if self.future is None and request != self._last_request and now >= self._next_fit:
            count, revision = request
            settings, window, percent = self.latest
            self._last_request, self._started = request, now
            self.status = "Fitting the latest requested window."

            def estimate():
                record = live_record(
                    self.history,
                    count,
                    self.period,
                    window=window,
                    percent=percent,
                    warmup=self.warmup,
                    block_samples=self.block_samples,
                    phase=self.phase,
                )
                fit = self.fit(record, settings)
                if not np.isfinite(fit.rrse) or not np.all(np.isfinite(fit.prediction)):
                    raise ValueError("The model did not produce a finite free-run prediction.")
                return LiveModel(record, fit, settings, revision, datetime.now())

            self.future = self.executor.submit(estimate)
        return self.published

    def stop(self):
        """Invalidate pending results without keeping the acquisition open."""
        self._stopped = True
        if self.future is not None:
            self.future.cancel()
        self.executor.shutdown(wait=False, cancel_futures=True)
        return self.published
