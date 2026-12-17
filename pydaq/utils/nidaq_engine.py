"""Pure-Python NI-DAQmx hardware-timed acquisition and low-latency I/O helpers.

This module intentionally has zero Qt or pyqtgraph imports so ``pydaq.utils``
remains lightweight and importable in headless environments.
"""

from __future__ import annotations

import numpy as np

try:
    from nidaqmx.constants import AcquisitionType
    from nidaqmx.errors import DaqError
except Exception:  # pragma: no cover - nidaqmx absent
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
            sample_mode=AcquisitionType.FINITE,
            samps_per_chan=int(n_samples),
        )
        return True
    except DaqError:
        return False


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


def read_single_sample(task, n_channels: int) -> np.ndarray:
    """Read one sample across ``n_channels`` for low-latency closed-loop control."""
    raw = task.read()
    arr = np.asarray(raw, dtype=np.float64)
    return arr.reshape(n_channels)


def write_single_sample(task, values) -> None:
    """Write one sample (scalar or 1-D vector) for low-latency closed-loop control."""
    task.write(values)
