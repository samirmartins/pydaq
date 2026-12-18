"""Pure-Python NI-DAQmx hardware-timed acquisition and low-latency I/O helpers.

This module intentionally has zero Qt or pyqtgraph imports so ``pydaq.utils``
remains lightweight and importable in headless environments.
"""

from __future__ import annotations

import time
import warnings

import numpy as np

try:
    import nidaqmx
    from nidaqmx import stream_readers, stream_writers
    from nidaqmx.constants import AcquisitionType
    from nidaqmx.errors import DaqError
except Exception:  # pragma: no cover - nidaqmx absent
    nidaqmx = None
    AcquisitionType = None
    DaqError = Exception


def configure_ai_continuous(
    task,
    fs: float,
    buffer_seconds: float = 2.0,
    min_buffer_samples: int = 1000,
) -> bool:
    """Configure continuous hardware-timed sample clock on an AI task.

    Returns ``True`` if hardware timing was configured, ``False`` if the driver
    does not support it (caller can fall back to software-timed reads).
    """
    if AcquisitionType is None:
        return False
    buf_size = max(int(min_buffer_samples), int(round(float(fs) * float(buffer_seconds))))
    try:
        task.timing.cfg_samp_clk_timing(
            rate=float(fs),
            sample_mode=AcquisitionType.CONTINUOUS,
            samps_per_chan=buf_size,
        )
        return True
    except DaqError:
        return False


def configure_ao_finite(
    task,
    fs: float,
    n_samples: int,
    source: str = "",
) -> bool:
    """Configure finite hardware-timed sample clock on an AO task.

    Returns ``True`` on boards with hardware-timed AO (e.g. USB-6001/6211/X-Series)
    and ``False`` on boards with software-timed AO only (e.g. NI USB-6008/6009).
    """
    if AcquisitionType is None or int(n_samples) < 2:
        return False
    try:
        task.timing.cfg_samp_clk_timing(
            rate=float(fs),
            source=source,
            sample_mode=AcquisitionType.FINITE,
            samps_per_chan=int(n_samples),
        )
        return True
    except DaqError:
        return False


def release_ao(task, channels, min_val: float, max_val: float) -> None:
    """Close an AO task and leave its outputs at 0 V, or at the limit closest to it.

    The final value needs a task of its own: one configured for a buffered
    waveform refuses to write a single sample.
    """
    for action in (task.stop, task.close):
        try:
            action()
        except Exception:
            pass
    low, high = sorted((float(min_val), float(max_val)))
    safe = min(max(0.0, low), high)
    try:
        with nidaqmx.Task() as final:
            final.ao_channels.add_ao_voltage_chan(",".join(channels), min_val=low, max_val=high)
            final.write(safe if len(channels) == 1 else [safe] * len(channels))
    except Exception as err:
        warnings.warn(
            f"[PYDAQ] Hardware error: could not set {', '.join(channels)} to {safe:g} V, "
            f"so the output may still be on. Details: {err}"
        )


def read_ai_chunk(
    task,
    n_samples: int,
    n_channels: int,
    timeout: float = 10.0,
) -> np.ndarray:
    """Read ``n_samples`` per channel from an AI task as a ``(n_channels, n_samples)`` float64 array."""
    raw = task.read(number_of_samples_per_channel=int(n_samples), timeout=timeout)
    arr = np.asarray(raw, dtype=np.float64)
    if n_channels == 1:
        return arr.reshape(1, -1)
    if arr.ndim == 1:
        return arr.reshape(n_channels, -1)
    return arr


class SingleSampleIO:
    """One reading and one writing per cycle, for closed loops.

    The tasks stay started and the arrays are allocated only once, so each cycle
    costs little more than the driver call.
    """

    def __init__(self, task_ai, n_ai: int, task_ao=None, n_ao: int = 1) -> None:
        self._reader = stream_readers.AnalogMultiChannelReader(task_ai.in_stream)
        self._inputs = np.zeros(n_ai, dtype=np.float64)
        task_ai.start()
        if task_ao is not None:
            self._writer = stream_writers.AnalogMultiChannelWriter(task_ao.out_stream)
            self._outputs = np.zeros(n_ao, dtype=np.float64)
            task_ao.start()
        self.origin = time.perf_counter()

    def read(self) -> np.ndarray:
        """Return one sample per channel. The next reading overwrites the same array."""
        self._reader.read_one_sample(self._inputs)
        self.read_time = time.perf_counter() - self.origin
        return self._inputs

    def write(self, values) -> None:
        self._outputs[:] = values
        self._writer.write_one_sample(self._outputs)
        self.write_time = time.perf_counter() - self.origin
