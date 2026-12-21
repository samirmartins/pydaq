"""Continuous excitation and disk-backed sample history for identification."""

from itertools import count
from tempfile import TemporaryFile
from threading import Lock

import numpy as np


class LiveExcitation:
    """Repeat a complete, deterministic waveform without resetting its phase."""

    def __init__(self, values, period, block_samples, *, arduino=False):
        self.values = np.asarray(values, dtype=np.float64)
        self.values.setflags(write=False)
        self.period = period
        self.block_samples = block_samples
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

    def append_sample(self, timestamp, channels):
        self.append_chunk([timestamp], {name: [value] for name, value in channels.items()})

    def append_chunk(self, timestamps, channels):
        chunk = np.column_stack((timestamps, channels["inp"], channels["out"])).astype(np.float64, copy=False)
        if not len(chunk):
            return
        data = chunk.tobytes()
        with self._lock:
            self._file.seek(self._count * 24)
            if self._file.write(data) != len(data):
                raise OSError("Incomplete write to the live identification sample history.")
            self._count += len(chunk)

    def snapshot(self, selection=slice(None)):
        with self._lock:
            length = self._count
            mapped = (np.memmap(self._file, dtype=np.float64, mode="r", shape=(length, 3))
                      if length else np.empty((0, 3)))
        samples = np.array(mapped[selection], copy=True)
        samples.setflags(write=False)
        return samples[:, 0], {"inp": samples[:, 1], "out": samples[:, 2]}

    def close(self):
        self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
