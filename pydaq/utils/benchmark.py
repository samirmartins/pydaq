"""Measurements behind the Performance Benchmark. No Qt, so they run and test on their own."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

MARGIN = 1.5  # recommended control period over the 99th percentile of the round trip
MAX_LATE = 0.01  # fraction of late cycles accepted at the recommended control period
RATE_TOLERANCE = 0.05  # accepted difference between the measured and the requested stream rate


def nice_period(seconds: float) -> float:
    """Smallest 1, 2 or 5 x 10^n seconds that is not shorter than ``seconds``."""
    exponent = math.floor(math.log10(seconds))
    for step in (1, 2, 5, 10):
        value = float(f"{step * 10.0 ** exponent:.12g}")
        if value >= seconds * (1 - 1e-9):
            return value
    raise AssertionError("unreachable")


@dataclass(frozen=True)
class RoundTrip:
    """How long one cycle (read the inputs, write the outputs) takes, in seconds."""

    median: float
    p99: float
    worst: float
    cycles: int


def summarize_round_trip(latencies) -> RoundTrip:
    values = np.asarray(latencies, dtype=np.float64)
    return RoundTrip(
        median=float(np.median(values)),
        p99=float(np.percentile(values, 99)),
        worst=float(values.max()),
        cycles=int(values.size),
    )


def recommend_control_period(round_trip: RoundTrip) -> float:
    """Shortest period the computer can keep, with room for its slow cycles."""
    return nice_period(round_trip.p99 * MARGIN)


@dataclass(frozen=True)
class PeriodCheck:
    """A computer-timed loop run at ``ts``, like PID, LQR and data-driven control."""

    ts: float
    cycles: int
    late: float  # fraction of cycles that ended after the next one should have started
    jitter: float  # 99th percentile of how far each cycle started from its schedule, in seconds

    @property
    def ok(self) -> bool:
        return self.cycles >= 2 and self.late <= MAX_LATE


def evaluate_schedule(starts, ends, ts: float) -> PeriodCheck:
    """Cycle ``k`` should start at ``k * ts`` and end before ``(k + 1) * ts``."""
    starts = np.asarray(starts, dtype=np.float64)
    ends = np.asarray(ends, dtype=np.float64)
    if starts.size == 0:
        return PeriodCheck(ts=ts, cycles=0, late=1.0, jitter=float("nan"))
    k = np.arange(starts.size)
    return PeriodCheck(
        ts=ts,
        cycles=int(starts.size),
        late=float(np.mean(ends > (k + 1) * ts)),
        jitter=float(np.percentile(np.abs(starts - k * ts), 99)),
    )


def measured_rate(arrivals):
    """Samples per second between the first and the last ``(time, total samples)``, or None."""
    if len(arrivals) < 2:
        return None
    (t0, n0), (t1, n1) = arrivals[0], arrivals[-1]
    return (n1 - n0) / (t1 - t0) if t1 > t0 else None


def keeps_rate(measured, requested) -> bool:
    return measured is None or measured >= requested * (1 - RATE_TOLERANCE)
