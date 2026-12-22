"""Design a complete PRBS experiment on the acquisition sampling grid."""

from dataclasses import dataclass
import math

from .signals import PRBS_TAPS


@dataclass(frozen=True)
class PRBSDesign:
    bits: int
    samples_per_bit: int
    sample_period: float
    periods: int

    @property
    def bit_duration(self):
        return self.samples_per_bit * self.sample_period

    @property
    def period_samples(self):
        return (2**self.bits - 1) * self.samples_per_bit

    @property
    def samples(self):
        return self.periods * self.period_samples

    @property
    def duration(self):
        return self.samples * self.sample_period

    @property
    def last_sample_time(self):
        """The existing duration-based acquisition includes a sample at time zero."""
        return (self.samples - 1) * self.sample_period


@dataclass(frozen=True)
class PRBSSelection:
    plan: PRBSDesign
    tau: float
    settling_time: float
    source: str
    estimate: object = None


def design_prbs(tau, settling_time, sample_period, max_duration, *, periods=1,
                min_period_samples=1, max_samples=1_000_000):
    """Find a complete design using Aguirre's bit duration range."""
    times = (tau, settling_time, sample_period, max_duration)
    if not all(math.isfinite(value) and value > 0 for value in times):
        raise ValueError("All design times must be finite and positive.")
    counts = (periods, min_period_samples, max_samples)
    if not all(type(value) is int and value > 0 for value in counts):
        raise ValueError("Period and sample counts must be positive integers.")

    first_bit = max(1, math.ceil(math.nextafter(tau / (10 * sample_period), -math.inf)))
    last_bit = math.floor(math.nextafter(tau / (3 * sample_period), math.inf))
    if first_bit > last_bit:
        raise ValueError("The sample period is too long for the PRBS bit duration range.")

    target_bit = round(tau / (5 * sample_period))
    min_samples = max(min_period_samples, math.ceil(math.nextafter(settling_time / sample_period, -math.inf)))
    budget = math.floor(math.nextafter(max_duration / sample_period, math.inf))
    candidates = []
    minimum = math.inf
    for bits in PRBS_TAPS:
        sequence_length = 2**bits - 1
        first = max(first_bit, (min_samples + sequence_length - 1) // sequence_length)
        if first > last_bit:
            continue
        collection_samples = periods * sequence_length
        minimum = min(minimum, first * collection_samples)
        last = min(last_bit, min(budget, max_samples) // collection_samples)
        if first <= last:
            bit_samples = min(max(target_bit, first), last)
            candidates.append(PRBSDesign(bits, bit_samples, sample_period, periods))

    if candidates:
        target = tau / 5
        return min(candidates, key=lambda plan: (abs(plan.bit_duration - target), plan.samples,
                                                 plan.bits))
    if minimum == math.inf:
        raise ValueError("No supported PRBS order can cover the required period.")
    if minimum > max_samples:
        raise ValueError(f"The design needs {minimum} samples and exceeds the {max_samples} sample limit.")
    raise ValueError(f"Allow at least {minimum * sample_period:g} s for {periods} complete PRBS period(s).")


def identification_reserve(start_time, sample_period, *, arduino=False):
    """Reserve the discarded prefix and two Arduino input/output alignment samples."""
    return math.ceil(math.nextafter(start_time / sample_period, -math.inf)) + (2 if arduino else 0)


def excitation_padding(start_time, sample_period, *, arduino, live):
    """Live signals repeat continuously. Fixed Arduino records drop one sample at each end."""
    if live:
        return 0, 0
    warmup = identification_reserve(start_time, sample_period)
    return (warmup + 1, 1) if arduino else (warmup, 0)


def prbs_record(plan, *, seed, low, high, acquired, expected, selection=None, live=None):
    """Describe the actual experiment settings and the available recording."""
    record = {
        "schema": "pydaq-prbs-design-v1",
        "mode": "automatic",
        "register_bits": plan.bits,
        "requested_seed": int(seed),
        "effective_seed": int(seed) % (2**plan.bits - 1),
        "sample_period_s": plan.sample_period,
        "samples_per_bit": plan.samples_per_bit,
        "bit_duration_s": plan.bit_duration,
        "periods": plan.periods,
        "period_samples": plan.period_samples,
        "analysis_samples": plan.samples,
        "expected_samples": expected,
        "recorded_samples": acquired,
        "requested_levels_v": [low, high],
    }
    if live is not None:
        warmup, phase, window = live
        width = plan.period_samples
        first = min(acquired, warmup + (-warmup - phase) % width)
        periods, trailing = divmod(acquired - first, width)
        record.update(acquisition="live", phase_samples=phase, expected_samples=None,
                      complete_periods=periods, analysis_samples=periods * width,
                      prefix_samples=first, trailing_samples=trailing)
        if window is not None:
            record["model_interval"] = [window.offset, window.offset + window.end]
    if selection is not None:
        record["step"] = {"source": selection.source, "tau_s": selection.tau,
                          "settling_time_s": selection.settling_time,
                          "delay_s": selection.estimate.delay if selection.estimate else None}
    return record


def save_prbs_record(directory, record):
    """Keep the sidecar in sync if a later manual recording reuses the folder."""
    import json
    from pathlib import Path
    from tempfile import NamedTemporaryFile

    path = Path(directory) / "prbs_design.json"
    if record is None:
        if not path.is_file():
            return
        try:
            previous = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return
        if not isinstance(previous, dict) or previous.get("schema") != "pydaq-prbs-design-v1":
            return
        record = {"schema": "pydaq-prbs-design-v1", "mode": "manual"}

    file = NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False)
    temporary = Path(file.name)
    try:
        with file:
            json.dump(record, file, indent=2)
            file.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
