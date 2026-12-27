"""Time in seconds relative to a DAQmx task or a host-paced session."""

import warnings

import numpy as np


class NITiming:
    def __init__(self, device, period, channels):
        from nidaqmx.system import Device

        self.device = device
        self.simulated = Device(device).is_simulated
        self.channels = list(channels)
        self.requested_s = period
        self.source = "host read completion"
        self.channel_interval_s = None
        self.rate_hz = None
        self.position = 0
        self.dropped = 0
        self.host_overruns = 0
        self.pauses = 0
        self.error = None
        self.output_source = None
        self.paired = True

    def start_clock(self, task):
        rate = float(task.timing.samp_clk_rate)
        if not np.isfinite(rate) or rate <= 0:
            raise ValueError("Invalid DAQmx sample clock rate")
        self.rate_hz = rate
        self.source = "DAQmx sample clock"
        if len(self.channels) > 1:
            from nidaqmx.errors import DaqError
            from nidaqmx.system import Device

            try:
                if Device(self.device).ai_simultaneous_sampling_supported:
                    self.channel_interval_s = 0.0
                else:
                    self.channel_interval_s = 1.0 / task.timing.ai_conv_rate
            except (AttributeError, DaqError):
                warnings.warn(
                    "Channel conversion timing unavailable. Reporting scan times.", stacklevel=2
                )
        return rate

    def columns(self, times):
        """Each scan starts at its first conversion in task channel order."""
        times = np.asarray(times)
        interval = self.channel_interval_s or 0.0
        return {ch: times + i * interval for i, ch in enumerate(self.channels)}

    def scans(self, task, count):
        """DAQmx reports the position of the next scan, even after short reads."""
        if count == 0:
            raise ValueError("Empty DAQmx read")
        end = task.in_stream.curr_read_pos
        start = end - count
        if start < self.position:
            raise ValueError("DAQmx read position moved backwards")
        self.dropped += start - self.position
        self.position = end
        return np.arange(start, end, dtype=np.float64) / self.rate_hz

    def start_pair(self, ai, ao, waveform, *, require_trigger=False, strict=False):
        """Arm output before the first AI sample clock edge, or decline before writing."""
        self.output_source = "AI sample clock edges"
        try:
            ao.triggers.start_trigger.cfg_dig_edge_start_trig(f"/{self.device}/ai/StartTrigger")
        except Exception as err:
            if require_trigger:
                from nidaqmx.errors import DaqError

                from .nidaq_engine import unsupported_clock

                if not isinstance(err, DaqError) or (strict and not unsupported_clock(err)):
                    raise
                return None
            self.paired = False
            warnings.warn(
                f"[PYDAQ] The input and the output are not synchronized. Details: {err}",
                stacklevel=2,
            )
        if ao.write(waveform, auto_start=False) != waveform.shape[-1]:
            raise ValueError("Incomplete DAQmx waveform write")
        ao.start()
        ai.start()
        return self.start_clock(ai)

    def paired_scans(self, task, count):
        times = self.scans(task, count)
        if self.dropped:
            raise ValueError("DAQmx scan gap interrupted input/output alignment")
        return times

    def regular(self, times):
        """Use the same interval tolerance as Arduino filtering and NCbT."""
        period = 1 / self.rate_hz if self.rate_hz else self.requested_s
        intervals = np.diff(times)
        return bool(
            np.all(intervals > 0) and np.all(np.abs(intervals - period) <= max(16e-6, 0.1 * period))
        )

    def check_host_pairing(self, reads, writes):
        """Each host-timed command follows its own reading and precedes the next."""
        reads, writes = np.asarray(reads), np.asarray(writes)
        self.paired = bool(
            reads.size
            and reads.shape == writes.shape
            and np.all(reads <= writes)
            and np.all(writes[:-1] < reads[1:])
        )

    def analysis_issue(self, times, expected):
        if self.error:
            return self.error
        if self.host_overruns:
            return "host missed a sampling deadline; increase the sample period"
        if self.dropped or len(times) != expected:
            return "the sample record is incomplete"
        if not self.paired:
            return "input and output timing is unsynchronized"
        if not self.regular(times):
            return "sampling intervals are irregular; check the sample period"
        return None

    def summary(self, times, expected=None):
        delta = np.diff(times)
        complete = self.error is None and (expected is None or len(times) == expected)
        valid = bool(
            complete and self.paired and len(times) and not self.dropped and np.all(delta > 0)
        )
        return dict(
            vars(self),
            unit="s",
            regular=self.regular(times),
            samples=len(times),
            complete=complete,
            valid=valid,
            intervals_s=dict(
                min=float(delta.min()), max=float(delta.max()), p99=float(np.percentile(delta, 99))
            )
            if delta.size
            else {},
        )

    def save(self, path, times, expected=None):
        from .base import save_timing_json

        report = self.summary(times, expected)
        save_timing_json(path, report)
