"""Static operating points shared by MERR, AILS and validation."""

from dataclasses import dataclass, replace
from math import ceil
from pathlib import Path

import numpy as np


def _settling_window(min_hold, period):
    # Keep settling verification time-based across sample periods (at least 2 samples per window).
    return max(2, ceil(min_hold / (3 * period)))


def identification_units(experiment):
    """The measured PV and applied MV may have different engineering units."""
    io = getattr(experiment, "_industrial_io", None)
    if io is not None and io[1] and io[2]:
        return io[2][0].unit or "EU", io[1][0].unit or "EU"
    return "V", "V"


def static_range_issue(static_range, dynamic_range, *, unit="V"):
    if dynamic_range is None:
        return None
    low, high = static_range
    start, end = dynamic_range
    if start < low - 1e-9 or end > high + 1e-9:
        return (
            f"The static range ({low:g}–{high:g} {unit}) does not cover the applied excitation "
            f"({start:g}–{end:g} {unit}). Extend the static curve or reduce the excitation range."
        )
    return None


@dataclass(frozen=True)
class StaticCurve:
    """One ordered operating branch, with optional local gain at each point."""

    samples: np.ndarray
    source: str
    description: str = ""
    polynomial_coefficients: tuple | None = None

    def __post_init__(self):
        data = np.array(self.samples, dtype=float, copy=True)
        if data.ndim != 2 or data.shape[1] not in (2, 3):
            raise ValueError("Supply static input and output columns, followed by optional gain.")
        if len(data) < 4:
            raise ValueError(
                "Use at least four static points to reserve training and validation points."
            )
        if not np.all(np.isfinite(data)):
            raise ValueError("Static input, output and gain must be finite.")
        if len(np.unique(data[:, 0])) != len(data):
            raise ValueError(
                "Use one operating branch with distinct inputs. Separate hysteresis branches first."
            )
        data.setflags(write=False)
        object.__setattr__(self, "samples", data)

    @classmethod
    def from_file(cls, name):
        path = Path(name)
        separator = "," if path.suffix.lower() == ".csv" else None
        try:
            with path.open(encoding="utf-8-sig") as file:
                first = file.readline().lower().strip().split(separator)
            header = first and first[0].strip() in {"u", "input", "input_v", "entrada"}
            data = np.loadtxt(
                path, ndmin=2, delimiter=separator, encoding="utf-8-sig", skiprows=int(bool(header))
            )
        except (OSError, ValueError) as exc:
            raise ValueError(f"Could not read the static curve: {exc}") from exc
        return cls(data, "Imported", path.name)

    @classmethod
    def from_polynomial(cls, coefficients, low, high, points):
        coefficients = np.asarray(coefficients, dtype=float)
        if (
            coefficients.ndim != 1
            or not coefficients.size
            or not np.all(np.isfinite(coefficients))
            or not np.isfinite(low)
            or not np.isfinite(high)
            or low >= high
            or type(points) is not int
            or points < 4
        ):
            raise ValueError(
                "Enter finite polynomial coefficients, ordered input limits and at least four points."
            )
        polynomial = np.polynomial.Polynomial(coefficients)
        inputs = np.linspace(low, high, points)
        outputs = polynomial(inputs)
        gain = polynomial.deriv()(inputs)
        return cls(
            np.column_stack((inputs, outputs, gain)),
            "Theoretical",
            f"Polynomial coefficients in increasing power order: {coefficients.tolist()}",
            tuple(coefficients.tolist()),
        )

    def indices(self):
        """Hold out interior levels while preserving both training endpoints."""
        samples = np.arange(len(self.samples))
        validation = samples[1:-1:3]
        if len(validation) < 2:
            validation = samples[[1, -2]]
        training = np.setdiff1d(samples, validation, assume_unique=True)
        return training, validation

    @property
    def has_gain(self):
        return self.samples.shape[1] == 3

    @property
    def input_range(self):
        inputs = self.samples[:, 0]
        return float(inputs.min()), float(inputs.max())

    def pair_training(self, count):
        """Interpolate only training points along the original order for MERR pairing."""
        index, _ = self.indices()
        training = self.samples[index, :2]
        positions = np.arange(len(training))
        target = np.linspace(0, len(training) - 1, count)
        return np.column_stack([np.interp(target, positions, column) for column in training.T])


@dataclass(frozen=True)
class TheoryAgreement:
    samples: int
    rmse: float
    bias: float


def compare_theory_to_measurements(theory, measured):
    if theory.polynomial_coefficients is None:
        raise ValueError("Experimental comparison requires a theoretical polynomial.")
    low, high = theory.input_range
    inputs, outputs = measured.samples[:, :2].T
    if np.any((inputs < low - 1e-9) | (inputs > high + 1e-9)):
        raise ValueError("The experimental points must be inside the theoretical input domain.")
    predicted = np.polynomial.polynomial.polyval(
        np.clip(inputs, low, high), theory.polynomial_coefficients
    )
    errors = predicted - outputs
    return TheoryAgreement(
        len(inputs), float(np.linalg.norm(errors) / np.sqrt(len(inputs))), float(np.mean(errors))
    )


@dataclass(frozen=True)
class StaticSweepSettings:
    low: float = 0.0
    high: float = 5.0
    points: int = 10
    min_hold: float = 0.8
    max_hold: float = 8.0
    tolerance: float = 0.025
    return_sweep: bool = False
    branch: str = "ascending"
    auto_hold: bool = False

    def with_settling_time(self, settling_time, period):
        """Derive automatic hold limits from a measured step settling time."""
        ts_val = float(settling_time)
        if not np.isfinite(ts_val) or ts_val <= 0:
            raise ValueError("Settling time must be finite and positive.")
        period_val = float(period)
        if not np.isfinite(period_val) or period_val <= 0:
            raise ValueError("Sample period must be finite and positive.")
        min_hold = round(max(0.2, 1.5 * ts_val), 4)
        window = _settling_window(min_hold, period_val)
        required_max = (3 * window - 1) * period_val
        max_hold = max(round(max(4.0 * min_hold, 6.0 * ts_val), 4), required_max)
        return replace(self, min_hold=min_hold, max_hold=max_hold, auto_hold=True)

    def plan(
        self, period, *, arduino, bounds=None, output_bounds=None, input_unit="V", output_unit="V"
    ):
        if (
            self.auto_hold
            and np.isfinite(period)
            and period > 0
            and np.isfinite(self.min_hold)
            and self.min_hold > 0
        ):
            required_max = (3 * _settling_window(self.min_hold, period) - 1) * period
            if self.max_hold < required_max:
                self = replace(self, max_hold=required_max)
        if not np.all(
            np.isfinite([self.low, self.high, period, self.min_hold, self.max_hold, self.tolerance])
        ):
            raise ValueError("Static sweep levels, times and tolerance must be finite.")
        limits = bounds if bounds is not None else ((0.0, 5.0) if arduino else (-10.0, 10.0))
        if any(value is None or not np.isfinite(value) for value in limits):
            raise ValueError("Configure finite actuator engineering bounds before the sweep.")
        if not limits[0] <= self.low < self.high <= limits[1]:
            raise ValueError(
                f"Choose increasing static input limits within {limits[0]:g} to {limits[1]:g} {input_unit}."
            )
        if (
            not 0 < period <= self.max_hold
            or not 0 < self.min_hold < self.max_hold
            or self.tolerance <= 0
        ):
            raise ValueError(
                "Use a positive period, settling tolerance and ordered positive hold times."
            )
        if not 4 <= self.points <= 61 or self.branch not in ("ascending", "descending"):
            raise ValueError("Choose 4–61 operating points and a sweep direction.")
        if self.branch == "descending" and not self.return_sweep:
            raise ValueError("Enable the return sweep to use the descending branch.")
        return StaticSweep(
            self,
            period,
            arduino,
            output_bounds=output_bounds if bounds is not None else limits,
            input_unit=input_unit,
            output_unit=output_unit,
        )


@dataclass(frozen=True)
class StaticOperatingPoint:
    input_v: float
    output_v: float
    dispersion_v: float
    samples: int
    settled_at_s: float


class StaticSweep:
    """Only move to the next operating point after observing a stable applied level."""

    def __init__(
        self, settings, period, arduino, *, output_bounds=None, input_unit="V", output_unit="V"
    ):
        from collections import deque

        self.settings, self.period = settings, period
        self.resolution = 5 / 1023 if arduino else 0.001
        self.limits = tuple(bound for bound in (output_bounds or ()) if bound is not None)
        self.input_unit, self.output_unit = input_unit, output_unit
        self.levels = np.linspace(settings.low, settings.high, settings.points)
        if settings.return_sweep:
            self.levels = np.r_[self.levels, self.levels[-2::-1]]
        self.duty = np.floor(self.levels / 5 * 255).astype(int) if arduino else None
        self.applied = self.duty * 5 / 255 if arduino else self.levels
        if len(np.unique(self.applied[: settings.points])) != settings.points:
            raise ValueError("Choose distinct applied levels after Arduino PWM quantization.")
        self.window = _settling_window(settings.min_hold, period)
        if settings.max_hold < (3 * self.window - 1) * period:
            raise ValueError(
                "Increase the maximum hold to collect three settling windows per level."
            )
        self.tail = deque(maxlen=3 * self.window)
        self.events = {}
        self.points = []
        self.saturated_points = []
        self.phase = 0
        self.started = None

    @property
    def current(self):
        return self.applied[self.phase]

    @property
    def done(self):
        return len(self.points) == len(self.levels)

    @property
    def ready(self):
        return len(self.points) > self.phase

    def advance(self):
        self.phase += 1
        self.started = None
        self.tail.clear()

    def schedule(self, index, pin):
        self.events[index] = self.levels[self.phase]
        return {pin: int(self.duty[self.phase])}

    def __contains__(self, index):
        return index in self.events

    def __getitem__(self, indices):
        return np.asarray([self.events.get(int(index), 0.0) for index in indices])

    def observe(self, stamp, command, response):
        if self.ready or abs(command - self.current) > 1e-8:
            return
        if self.started is None:
            self.started = stamp
        elapsed = stamp - self.started
        self.tail.append(response)
        if elapsed < self.settings.min_hold or len(self.tail) < self.tail.maxlen:
            return
        windows = np.asarray(self.tail).reshape(3, self.window)
        medians = np.median(windows, axis=1)
        spread = np.std(windows)
        center = float(np.mean(windows))
        band = max(self.settings.tolerance, 2 * self.resolution)
        stable = np.ptp(medians) <= band and np.max(abs(windows - center)) <= 2 * band
        changed = not self.points or abs(center - self.points[-1].output_v) > band
        if stable and (changed or elapsed + self.period / 10 >= self.settings.max_hold):
            point = StaticOperatingPoint(
                float(command), center, float(spread), windows.size, float(stamp)
            )
            self.points.append(point)
            if any(abs(center - bound) <= self.resolution for bound in self.limits):
                self.saturated_points.append(point)
        elif elapsed >= self.settings.max_hold:
            raise ValueError(
                f"The static output did not settle at {command:g} {self.input_unit} within the maximum hold."
            )

    def curve(self, branch):
        if not self.done:
            raise ValueError("The static sweep is incomplete.")
        if branch == "descending" and not self.settings.return_sweep:
            raise ValueError("Repeat with a return sweep to use the descending branch.")
        length = self.settings.points
        points = self.points[:length] if branch == "ascending" else self.points[length - 1 :]
        samples = [[point.input_v, point.output_v] for point in points]
        return StaticCurve(samples, "Measured", f"{branch.capitalize()} static sweep")
