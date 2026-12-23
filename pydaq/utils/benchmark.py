"""Measurements behind the Performance Benchmark. No Qt, so they run and test on their own."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

import numpy as np

from pydaq.utils.streaming import GrowableChannelBuffer
from pydaq.utils.timing import precise_sleep_until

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

    measured_hz: float | None = None
    action_us: float | None = None
    compute_us: float | None = None
    ack_us: float | None = None
    baud: int | None = None
    error: str = ""
    latency_spread_us: float = 0.
    scan_span_us: float = 0.
    durations_s: tuple[float, ...] = ()  # paired measurements from this period check only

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
        durations_s=tuple(ends - starts),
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


class ControlLoad:
    """The arithmetic and bookkeeping of one LQR cycle, with zero gain so that the output stays at 0.

    Running it in every benchmark cycle makes the check cost what a real control cycle costs.
    """

    def __init__(self, n_inputs, n_outputs=1):
        self.K = np.zeros((n_outputs, n_inputs))
        self.x_ref = np.zeros((n_inputs, 1))
        self.u_eq = np.zeros((n_outputs, 1))
        self.C = np.eye(n_inputs)
        self.D = np.zeros((n_inputs, n_outputs))
        keys = [f"{kind}:{i}" for kind in ("x", "e", "y") for i in range(n_inputs)]
        self.buffer = GrowableChannelBuffer(keys + [f"u:{i}" for i in range(n_outputs)], initial_capacity=4096)
        self._t0 = time.perf_counter()

    def __call__(self, readings):
        """Return the output for ``readings``, which is always 0."""
        x = np.asarray(readings, dtype=np.float64).reshape(-1, 1)
        e = x - self.x_ref
        u = np.clip(-self.K @ e + self.u_eq, 0, 5)
        y = self.C @ x + self.D @ u
        u_out = [float(value) for value in u.flat]
        sample = {}
        for i in range(x.shape[0]):
            sample[f"x:{i}"] = float(x[i][0])
            sample[f"e:{i}"] = float(e[i][0])
            sample[f"y:{i}"] = float(y[i][0])
        for i, value in enumerate(u_out):
            sample[f"u:{i}"] = value
        self.buffer.append_sample(time.perf_counter() - self._t0, sample)
        return u_out


def measure_round_trip(cycle, duration_s, stop_event, max_cycles=2000):
    """Run ``cycle`` back to back and return how long each one took, or None if cancelled."""
    latencies = []
    end = time.perf_counter() + duration_s
    while time.perf_counter() < end and len(latencies) < max_cycles:
        if stop_event.is_set():
            return None
        t0 = time.perf_counter()
        cycle()
        latencies.append(time.perf_counter() - t0)
    return None if stop_event.is_set() else np.asarray(latencies)


def run_at_period(cycle, ts, duration_s, stop_event):
    """Run ``cycle`` every ``ts`` seconds, as the control loops do, or return None if cancelled.

    The run ends early once it has more late cycles than it may have, since it can no longer pass.
    """
    starts, ends = [], []
    cycles = max(10, round(duration_s / ts))
    allowed_late, late = math.floor(MAX_LATE * cycles), 0
    t0 = time.perf_counter()
    for k in range(cycles):
        if not precise_sleep_until(t0 + k * ts, stop_event=stop_event):
            return None
        start = time.perf_counter()
        cycle()
        starts.append(start - t0)
        ends.append(time.perf_counter() - t0)
        late += ends[-1] > (k + 1) * ts
        if late > allowed_late:
            break
    return None if stop_event.is_set() else evaluate_schedule(starts, ends, ts)


@dataclass(frozen=True)
class ControlResult:
    round_trip: RoundTrip
    checks: tuple  # PeriodCheck of each period tried, the last one decides
    latencies: np.ndarray  # round trip of each cycle, in seconds

    recommended_s: float | None = None
    verified_s: float | None = None
    adaptive: bool = False

    @property
    def ts(self):
        """Shortest period checked without late cycles, or None."""
        if self.adaptive:
            return self.verified_s
        return self.checks[-1].ts if self.checks and self.checks[-1].ok else None


def benchmark_control(cycle, stop_event, probe_s=2.0, check_s=2.0, budget_s=10.0, max_cycles=2000):
    """Measure the round trip of ``cycle``, then confirm the period it recommends.

    A period with late cycles is replaced by the next 1, 2 or 5 x 10^n value until one passes or
    the checks have taken ``budget_s`` seconds. Returns None if cancelled.
    """
    latencies = measure_round_trip(cycle, probe_s, stop_event, max_cycles)
    if latencies is None:
        return None
    round_trip = summarize_round_trip(latencies)
    ts = recommend_control_period(round_trip)
    checks = []
    deadline = time.perf_counter() + budget_s
    while True:
        check = run_at_period(cycle, ts, check_s, stop_event)
        if check is None:
            return None
        checks.append(check)
        if check.ok or time.perf_counter() >= deadline:
            break
        ts = nice_period(ts * 1.01)
    return ControlResult(round_trip, tuple(checks), latencies)
