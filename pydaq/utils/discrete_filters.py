"""Discrete-time filter evaluation and q^-1 polynomial helpers for Data-Driven Control."""

import numpy as np


class DiscreteFilter:
    """
    Simple discrete-time filter used to evaluate each controller basis function
    sample by sample.

    The transfer function is represented in q^-1 as:

        H(q) = B(q) / A(q)

    with:

        y[k] = b0*x[k] + b1*x[k-1] + ...
               - a1*y[k-1] - a2*y[k-2] - ...

    The first denominator coefficient is normalized to 1.
    """

    def __init__(self, numerator, denominator):
        self.b = np.asarray(numerator, dtype=float).flatten()
        self.a = np.asarray(denominator, dtype=float).flatten()

        if self.a.size == 0:
            raise ValueError("[PYDAQ] Denominator cannot be empty.")

        if np.isclose(self.a[0], 0.0):
            raise ValueError("[PYDAQ] First denominator coefficient cannot be zero.")

        self.b = self.b / self.a[0]
        self.a = self.a / self.a[0]

        self.x_memory = np.zeros(max(len(self.b), 1))
        self.y_memory = np.zeros(max(len(self.a) - 1, 1))

    def reset(self):
        """Reset internal filter states."""
        self.x_memory[:] = 0.0
        self.y_memory[:] = 0.0

    def update(self, x):
        """Update the filter with one input sample and return the current output sample."""
        self.x_memory[1:] = self.x_memory[:-1]
        self.x_memory[0] = float(x)

        y = 0.0

        for i in range(len(self.b)):
            y += self.b[i] * self.x_memory[i]

        for i in range(1, len(self.a)):
            y -= self.a[i] * self.y_memory[i - 1]

        if len(self.y_memory) > 0:
            self.y_memory[1:] = self.y_memory[:-1]
            self.y_memory[0] = y

        return float(y)


def create_default_reference_model(Ts, omega_bar=10.0, delay=3):
    """Create the default reference model used in the pyncbt closed-loop tutorial."""
    Ts = float(Ts)

    if Ts <= 0:
        raise ValueError("[PYDAQ] Sampling time Ts must be positive.")

    if delay < 0:
        raise ValueError("[PYDAQ] Delay must be non-negative.")

    alpha = np.exp(-Ts * float(omega_bar))

    num_M = np.zeros(delay + 1)
    num_M[-1] = (1.0 - alpha) ** 2

    den_M = np.array([1.0, -2.0 * alpha, alpha**2])

    return num_M, den_M


def create_default_ncbt_basis(order=6):
    """Create default NCbT basis matching the pyncbt closed-loop tutorial structure."""
    order = int(order)

    if order <= 0:
        raise ValueError("[PYDAQ] Basis order must be positive.")

    beta = []

    for i in range(order):
        numerator = [0.0] * i + [1.0]
        denominator = [1.0, -1.0]
        beta.append((numerator, denominator))

    return beta


def create_fir_basis(order):
    """Create FIR controller basis ``1, q^-1, q^-2, ..., q^-(order-1)``."""
    order = int(order)

    if order <= 0:
        raise ValueError("[PYDAQ] FIR order must be positive.")

    beta = []

    for i in range(order):
        numerator = [0.0] * i + [1.0]
        denominator = [1.0]
        beta.append((numerator, denominator))

    return beta


def trim_small_coefficients(poly, tolerance=1e-12):
    """Remove small numerical coefficients."""
    poly = np.asarray(poly, dtype=float).flatten()

    poly[np.abs(poly) < tolerance] = 0.0

    while len(poly) > 1 and np.isclose(poly[-1], 0.0):
        poly = poly[:-1]

    return poly


def validate_beta(beta):
    """Validate NCbT controller basis transfer functions."""
    if beta is None:
        raise ValueError(
            "[PYDAQ] beta must be provided. In NCbT, beta defines the controller structure."
        )

    if not isinstance(beta, list):
        raise ValueError("[PYDAQ] beta must be a list of basis transfer functions.")

    if len(beta) == 0:
        raise ValueError("[PYDAQ] beta cannot be empty.")

    for i, basis in enumerate(beta):
        if not isinstance(basis, (list, tuple)) or len(basis) != 2:
            raise ValueError(f"[PYDAQ] beta[{i}] must be a tuple/list: (numerator, denominator).")

        numerator, denominator = basis

        numerator = np.asarray(numerator, dtype=float).flatten()
        denominator = np.asarray(denominator, dtype=float).flatten()

        if numerator.size == 0:
            raise ValueError(f"[PYDAQ] beta[{i}] numerator cannot be empty.")

        if denominator.size == 0:
            raise ValueError(f"[PYDAQ] beta[{i}] denominator cannot be empty.")

        if np.isclose(denominator[0], 0.0):
            raise ValueError(f"[PYDAQ] beta[{i}] first denominator coefficient cannot be zero.")


def qpolyadd(poly_a, poly_b):
    """Add two polynomials represented in ascending powers of q^-1."""
    poly_a = np.asarray(poly_a, dtype=float).flatten()
    poly_b = np.asarray(poly_b, dtype=float).flatten()

    n = max(len(poly_a), len(poly_b))

    result = np.zeros(n)

    result[: len(poly_a)] += poly_a
    result[: len(poly_b)] += poly_b

    return trim_small_coefficients(result)


def qpolymul(poly_a, poly_b):
    """Multiply two polynomials represented in ascending powers of q^-1."""
    poly_a = np.asarray(poly_a, dtype=float).flatten()
    poly_b = np.asarray(poly_b, dtype=float).flatten()

    return trim_small_coefficients(np.convolve(poly_a, poly_b))


def normalize_transfer_function(num, den):
    """Normalize transfer function so that ``den[0] = 1``."""
    num = np.asarray(num, dtype=float).flatten()
    den = np.asarray(den, dtype=float).flatten()

    if den.size == 0:
        raise ValueError("[PYDAQ] Denominator cannot be empty.")

    if np.isclose(den[0], 0.0):
        raise ValueError("[PYDAQ] First denominator coefficient cannot be zero.")

    num = num / den[0]
    den = den / den[0]

    return trim_small_coefficients(num), trim_small_coefficients(den)
