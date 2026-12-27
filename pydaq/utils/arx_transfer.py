"""Incremental transfer functions for single-input ARX models."""

from fractions import Fraction

import numpy as np
from numpy.polynomial import Polynomial


def arx_coefficients(final_model, theta):
    """Return B(q), A(q) in ascending powers of q = z**-1."""
    codes = np.asarray(final_model)
    gains = np.asarray(theta, dtype=float).ravel()
    if codes.shape != (gains.size, 1) or not np.all(np.isfinite(gains)):
        raise ValueError("Expected finite coefficients of a single-input ARX model.")
    numerator = {}
    denominator = {0: 1.0}
    for (code,), gain in zip(codes, gains):
        if code == 0:  # The intercept cancels when taking differences of trajectories.
            continue
        signal, lag = divmod(int(code), 1000)
        if not (code == int(code) and (signal == 2 or (signal == 1 and lag > 0))):
            raise ValueError("Expected regressors of a single-input ARX model.")
        if signal == 2:
            numerator[lag] = numerator.get(lag, 0.0) + gain
        else:
            denominator[lag] = denominator.get(lag, 0.0) - gain

    def coefficients(terms):
        return np.trim_zeros([terms.get(k, 0.0) for k in range(max(terms, default=0) + 1)], "b")

    b, a = coefficients(numerator), coefficients(denominator)
    if len(b) == 0:
        raise ValueError("The ARX model has no input terms with nonzero coefficients.")
    return np.asarray(b), np.asarray(a)


def inverse_bilinear(b, a, sample_period):
    """Substitute q = (1 - s*T/2)/(1 + s*T/2), returning ascending powers of s."""
    if sample_period is None or not np.isfinite(sample_period) or sample_period <= 0:
        raise ValueError("A positive, finite sample period is required.")
    b = np.trim_zeros(np.asarray(b, dtype=float), "b")
    a = np.trim_zeros(np.asarray(a, dtype=float), "b")
    if not len(a) or not np.all(np.isfinite(a)) or not np.all(np.isfinite(b)):
        raise ValueError("Finite polynomials and a nonzero denominator are required.")

    # Exact arithmetic through the substitution preserves cancellations at z=-1
    # without rounding a small but nonzero high-order coefficient down to zero.
    plus = Polynomial([Fraction(1), Fraction(1)])
    minus = Polynomial([Fraction(1), Fraction(-1)])
    order = max(len(a), len(b)) - 1

    def substitute(coefficients):
        result = Polynomial([Fraction(0)])
        power = Polynomial([Fraction(1)])
        for lag in range(order, -1, -1):
            result *= minus
            if lag < len(coefficients):
                result += Fraction(float(coefficients[lag])) * power
            if lag:
                power *= plus
        return list(np.trim_zeros(result.coef, "b"))

    numerator, denominator = substitute(b), substitute(a)
    # Expand in the dimensionless variable s*T/2 and rescale only once per term.
    scale = Fraction(float(sample_period)) / 2
    leading = denominator[-1] * scale ** (len(denominator) - 1)

    def normalize(coefficients):
        factor = 1 / leading
        values = []
        try:
            for coefficient in coefficients:
                values.append(float(coefficient * factor))
                factor *= scale
        except OverflowError as error:
            raise ValueError(
                "The equivalent has coefficients outside the numeric range."
            ) from error
        if any(c and v == 0 for c, v in zip(coefficients, values)):
            raise ValueError("The equivalent has coefficients outside the numeric range.")
        return np.asarray(values or [0.0])

    return normalize(numerator), normalize(denominator)
