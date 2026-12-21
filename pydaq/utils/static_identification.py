"""Static operating points shared by MERR, AILS and validation."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class StaticCurve:
    """One ordered operating branch, with optional local gain at each point."""

    samples: np.ndarray
    source: str
    description: str = ""

    def __post_init__(self):
        data = np.array(self.samples, dtype=float, copy=True)
        if data.ndim != 2 or data.shape[1] not in (2, 3):
            raise ValueError("Supply static input and output columns, followed by optional gain.")
        if len(data) < 4:
            raise ValueError("Use at least four static points to reserve training and validation points.")
        if not np.all(np.isfinite(data)):
            raise ValueError("Static input, output and gain must be finite.")
        if len(np.unique(data[:, 0])) != len(data):
            raise ValueError("Use one operating branch with distinct inputs. Separate hysteresis branches first.")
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
            data = np.loadtxt(path, ndmin=2, delimiter=separator, encoding="utf-8-sig", skiprows=int(bool(header)))
        except (OSError, ValueError) as exc:
            raise ValueError(f"Could not read the static curve: {exc}") from exc
        return cls(data, "Imported", path.name)

    @classmethod
    def from_polynomial(cls, coefficients, low, high, points):
        coefficients = np.asarray(coefficients, dtype=float)
        if (coefficients.ndim != 1 or not coefficients.size or not np.all(np.isfinite(coefficients))
                or not np.isfinite(low) or not np.isfinite(high) or low >= high
                or type(points) is not int or points < 4):
            raise ValueError("Enter finite polynomial coefficients, ordered input limits and at least four points.")
        polynomial = np.polynomial.Polynomial(coefficients)
        inputs = np.linspace(low, high, points)
        outputs = polynomial(inputs)
        gain = polynomial.deriv()(inputs)
        return cls(np.column_stack((inputs, outputs, gain)), "Theoretical",
                   f"Polynomial coefficients in increasing power order: {coefficients.tolist()}")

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

    def pair_training(self, count):
        """Interpolate only training points along the original order for MERR pairing."""
        index, _ = self.indices()
        training = self.samples[index, :2]
        positions = np.arange(len(training))
        target = np.linspace(0, len(training) - 1, count)
        return np.column_stack([np.interp(target, positions, column) for column in training.T])
