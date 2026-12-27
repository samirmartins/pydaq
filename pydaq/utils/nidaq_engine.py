"""Pure-Python NI-DAQmx hardware-timed acquisition and low-latency I/O helpers.

This module intentionally has zero Qt or pyqtgraph imports so ``pydaq.utils``
remains lightweight and importable in headless environments.
"""

from __future__ import annotations

import time
import warnings
from typing import Any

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


def unsupported_clock(error):
    """Only known timing capability and routing failures permit a retry."""
    return error.error_code in {-200077, -200452, -89120, -89125}


def configure_ai_continuous(
    task,
    fs: float,
    buffer_seconds: float = 2.0,
    min_buffer_samples: int = 1000,
    *,
    strict=False,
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
    except DaqError as exc:
        if strict and not unsupported_clock(exc):
            raise
        return False


def configure_ao_finite(
    task,
    fs: float,
    n_samples: int,
    source: str = "",
    *,
    strict=False,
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
    except DaqError as exc:
        if strict and not unsupported_clock(exc):
            raise
        return False


def configure_ao_continuous(task, rate, samples, source, *, strict=False):
    """Configure repeating, hardware-clocked output where the device supports it."""
    try:
        task.timing.cfg_samp_clk_timing(
            rate, source=source, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=samples
        )
    except DaqError as exc:
        if strict and not unsupported_clock(exc):
            raise
        return False
    return True


def release_ao(task, channels, min_val: float, max_val: float) -> bool:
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
            f"so the output may still be on. Details: {err}",
            stacklevel=2,
        )
        return False
    return True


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
    """Closed-loop I/O. Select a clock before feedback begins, never mid-cycle."""

    def __init__(
        self, task_ai, n_ai: int, task_ao=None, n_ao: int = 1, *, clock=None, safe_output=0.0
    ):
        self.ai, self.ao = task_ai, task_ao
        self._reader = stream_readers.AnalogMultiChannelReader(task_ai.in_stream)
        self._inputs = np.zeros(n_ai, dtype=np.float64)
        self.clock: Any = None
        self.hardware = self.started = False
        self.deadline: Any = None
        self.safe_output = safe_output
        if task_ao is not None:
            self._writer = stream_writers.AnalogMultiChannelWriter(task_ao.out_stream)
            self._outputs = np.zeros(n_ao, dtype=np.float64)
            task_ao.start()
        self.begin(clock)

    def begin(self, clock, *, shared_clock=True):
        from nidaqmx.system import Device

        previous = self.clock
        if self.started:
            self.ai.stop()
        self.started = False
        self.clock = clock
        self.deadline = None
        self.offset = 0.0
        self.hardware = False
        if clock:
            device = Device(clock.device)
            clock.strategy = "C"
            clock.output_source = "host write completion"
            clock.host_events = []
            clock.host_fields = [
                "read_start",
                "received",
                "calculation_start",
                "command",
                "write_end",
            ]
            clock.host_clock = "perf_counter seconds, independent of DAQmx"
            clock.capabilities = {}
            for key in (
                "ai_samp_modes",
                "ao_samp_modes",
                "ai_trig_usage",
                "ao_trig_usage",
                "ai_simultaneous_sampling_supported",
                "ci_physical_chans",
            ):
                try:
                    value = getattr(device, key)
                    if key == "ci_physical_chans":
                        value = len(value)
                    clock.capabilities[key] = (
                        [v.name for v in value] if isinstance(value, list) else value
                    )
                except (AttributeError, DaqError):
                    clock.capabilities[key] = None
            modes = clock.capabilities["ai_samp_modes"] or []
            point = "HW_TIMED_SINGLE_POINT"
            if (
                self.ao is not None
                and shared_clock
                and point in modes
                and point in (clock.capabilities["ao_samp_modes"] or [])
            ):
                self._probe_shared_clock()
            if not self.hardware and "CONTINUOUS" in modes:
                self._configure(previous)
            if not self.hardware:
                clock.fallback = getattr(clock, "fallback", "No continuous input clock")
            print(
                f"[PYDAQ] {clock.device} {'[simulated]' if clock.simulated else ''} "
                f"control {clock.strategy}: {clock.source}, {clock.output_source}"
            )
        if not self.hardware:
            self.ai.start()
            self.started = True
        self.origin = time.perf_counter()

    def _probe_shared_clock(self):
        """Require three successful safe-output cycles before using a shared clock."""
        from nidaqmx.constants import Edge, RegenerationMode

        clock = self.clock
        self.ao.stop()
        origin = getattr(self, "origin", None)
        previous_events, clock.host_events = clock.host_events, []
        clock.strategy = "A"
        self._regen_disabled = False
        try:
            rate = 1 / clock.requested_s
            mode = AcquisitionType.HW_TIMED_SINGLE_POINT
            self.ai.timing.cfg_samp_clk_timing(rate, sample_mode=mode)
            self.ao.timing.cfg_samp_clk_timing(
                rate,
                source=f"/{clock.device}/ai/SampleClock",
                active_edge=Edge.FALLING,
                sample_mode=mode,
            )
            self.ao.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
            self._regen_disabled = True
            self.period = 1 / clock.start_clock(self.ai)
            self.hardware = True
            self.origin = time.perf_counter()
            for _ in range(3):
                self.read()
                self.write(self.safe_output)
            self.ai.stop()
            self.ao.stop()
            clock.output_source = "DAQmx generated count, host observation relative to scan receipt"
        except (DaqError, ValueError, RuntimeError) as exc:
            clock.shared_clock_rejected = str(exc)
            self._on_demand()
            clock.strategy = "C"
            clock.source = "host read completion"
            clock.rate_hz = clock.channel_interval_s = None
            self.hardware = False
        finally:
            if origin is not None:
                self.origin = origin
            clock.host_events = previous_events
            clock.position = clock.generated = clock.dropped = clock.host_overruns = 0
            clock.error = None
            self.started = False
            self.deadline = None

    def _on_demand(self):
        from nidaqmx.constants import SampleTimingType

        self.ai.stop()
        self.ao.stop()
        self.ai.timing.samp_timing_type = SampleTimingType.ON_DEMAND
        self.ao.timing.samp_timing_type = SampleTimingType.ON_DEMAND
        if self._regen_disabled:
            del self.ao.out_stream.regen_mode
            self._regen_disabled = False
        self.ao.start()
        self._writer.write_one_sample(np.full_like(self._outputs, self.safe_output))

    def _generated(self, expected):
        while True:
            self._fresh()
            count = self.ao.out_stream.total_samp_per_chan_generated
            if count == expected:
                self.clock.generated = count
                return
            if count != expected - 1 or expected < self.clock.position:
                self.clock.error = "Unexpected NI-DAQ generation index"
                raise RuntimeError(self.clock.error)
            time.sleep(min(0.0001, self.period / 50))

    def _probe_continuous(self, rate):
        # Some drivers reject restarting a previously clocked task on demand (-88700).
        with nidaqmx.Task() as probe:
            for channel in self.ai.ai_channels:
                probe.ai_channels.add_ai_voltage_chan(
                    channel.name,
                    terminal_config=channel.ai_term_cfg,
                    min_val=channel.ai_min,
                    max_val=channel.ai_max,
                )
            if not configure_ai_continuous(probe, rate):
                return False
            reader = stream_readers.AnalogMultiChannelReader(probe.in_stream)
            probe.start()
            if probe.timing.samp_clk_rate > 10:
                for _ in range(3):
                    reader.read_one_sample(self._inputs, timeout=0.25)
                    if probe.in_stream.avail_samp_per_chan:
                        raise ValueError("Driver delivers groups of scans")
            return True

    def _configure(self, previous):
        from nidaqmx.constants import SampleTimingType

        clock = self.clock
        try:
            rate = 1 / clock.requested_s
            # DDC restarts the same AI task after collection with a fresh timing record.
            reuse = (
                previous and previous.strategy == "B" and previous.requested_s == clock.requested_s
            )
            if not reuse and (
                not self._probe_continuous(rate) or not configure_ai_continuous(self.ai, rate)
            ):
                clock.fallback = "Continuous AI configuration rejected"
                return
            self.period = 1 / clock.start_clock(self.ai)
            clock.buffer_samples = getattr(self.ai.in_stream, "input_buf_size", None)
            clock.strategy = "B"
            clock.output_source = "host write completion relative to scan receipt (estimated)"
            self.hardware = True
        except (DaqError, ValueError) as exc:
            clock.fallback = str(exc)
            clock.source = "host read completion"
            clock.rate_hz = clock.channel_interval_s = None
            self.ai.timing.samp_timing_type = SampleTimingType.ON_DEMAND

    def pause(self):
        if self.hardware and self.started:
            self.ai.stop()
            self.started = False
            self.deadline = None
            if self.clock.strategy == "A":
                self._on_demand()
                self.hardware = False
            else:
                self.ao.write(self.safe_output)

    def _fresh(self):
        if not self.started:
            return
        backlog = self.ai.in_stream.avail_samp_per_chan
        if backlog:
            self.clock.dropped += backlog
            self.clock.error = "NI-DAQ scan backlog"
            raise RuntimeError(self.clock.error)
        if self.deadline is not None and time.perf_counter() >= self.deadline:
            self.clock.host_overruns += 1
            self.clock.error = "NI-DAQ feedback deadline missed"
            raise RuntimeError(self.clock.error)

    def read(self) -> np.ndarray:
        """Return one scan, rejecting stale and discontinuous feedback."""
        if not self.hardware and self.clock and self.clock.strategy == "A":
            self._probe_shared_clock()
            if not self.hardware:
                raise RuntimeError("Shared clock could not be restored")
        if self.hardware and not self.started:
            if self.clock.strategy == "A":
                self.ao.start()
            self.ai.start()
            self.started = True
            self.clock.position = 0
            self.offset = time.perf_counter() - self.origin if self.clock.host_events else 0.0
        start = time.perf_counter()
        if self.hardware:
            self._reader.read_one_sample(self._inputs, timeout=self.period + 0.25)
        else:
            self._reader.read_one_sample(self._inputs)
        self.received = time.perf_counter()
        self.read_time = self.received - self.origin
        if self.hardware:
            self.read_time = self.offset + self.clock.scans(self.ai, 1)[0]
            if self.clock.dropped:
                self.clock.error = "NI-DAQ scan gap"
                raise RuntimeError(self.clock.error)
            self.deadline = self.received + self.period
            self._fresh()
        if self.clock:
            self.clock.host_events.append([start, self.received, time.perf_counter()])
        return self._inputs

    def write(self, values) -> None:
        self._outputs[:] = values
        if self.hardware:
            self._fresh()
        synchronized = self.hardware and self.clock.strategy == "A"
        if synchronized:
            self._generated(self.clock.position - 1)
        start = time.perf_counter()
        if synchronized:
            self._writer.write_one_sample(self._outputs, timeout=max(0.0, self.deadline - start))
            self._generated(self.clock.position)
        else:
            self._writer.write_one_sample(self._outputs)
        end = time.perf_counter()
        self.write_time = end - self.origin
        if self.hardware and self.deadline is not None:
            self._fresh()
            self.write_time = self.read_time + (end - self.received)
        if self.clock:
            self.clock.host_events[-1].extend([start, end])
