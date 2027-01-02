"""Reproduce the v0.0.9 Linux release's floating-point tie choices in orthogonal forward regression.

The arithmetic order was measured against the release's OpenBLAS Haswell DGEMV
on finite float64 matrices. It is not a new term-selection rule. Other BLAS
builds may legitimately choose a different member of a collinear family.
"""
from types import FunctionType, MethodType

import numpy as np

try:
    from math import fma
except ImportError:  # CPython < 3.13; Pyodide and the release use native fma.
    from fractions import Fraction

    def fma(x, y, z):
        return float(Fraction(x) * Fraction(y) + Fraction(z))


def projected_column(matrix, target, column):
    """One score numerator, retaining the parent matrix's stride and column count."""
    rows, cols = matrix.shape
    x, y = matrix[:, column].tolist(), target.reshape(-1).tolist()
    total, tail = 0., rows - rows % 4
    if column < cols - cols % 4:
        for i in range(0, tail, 4):
            total += (fma(x[i+2], y[i+2], x[i]*y[i])
                      + fma(x[i+3], y[i+3], x[i+1]*y[i+1]))
        if rows - tail >= 2:
            total += x[tail]*y[tail] + x[tail+1]*y[tail+1]
            tail += 2
    elif cols == 1 and matrix.strides[0] == 8:
        for i in range(0, tail, 4):
            total += x[i]*y[i] + x[i+1]*y[i+1] + x[i+2]*y[i+2] + x[i+3]*y[i+3]
    elif cols in (2, 3) and matrix.strides[0] == 8*cols:
        for i in range(0, tail, 4):
            total += x[i]*y[i] + x[i+1]*y[i+1]
            total += x[i+2]*y[i+2] + x[i+3]*y[i+3]
    else:
        tail = 0
    for i in range(tail, rows):
        total += x[i] * y[i]
    return total


def _release_err(psi, target, i, energy, alpha, eps):
    from sysidentpy._lib._err import _compute_err_slice

    scores = _compute_err_slice(psi, target, i, energy, alpha, eps)
    block = psi[i:, i:]
    if not scores.size or not isinstance(block, np.ndarray) or block.dtype != np.float64 or block.strides[1] != 8:
        return scores
    # No need to reproduce individual ulps for an unambiguous pivot.
    peak = np.max(scores)
    ties = np.flatnonzero(peak - scores <= np.finfo(float).eps * len(block) * abs(peak))
    if len(ties) > 1:
        denominator = np.sum(block * block, axis=0) + alpha
        for j in ties:
            dot = projected_column(block, target[i:], j)
            scores[j] = dot*dot / ((denominator[j] or np.finfo(float).eps) * energy) + eps
    return scores


def fit_selector(model, **data):
    """Bind the pinned SysIdentPy OFR loop for this fit only, never globally."""
    from sysidentpy.model_structure_selection import FROLS, MERR

    if type(model) not in (FROLS, MERR):
        return model.fit(**data)
    # Both selectors use the same OFR loop. MERR passes either dynamic or mixed
    # regressors into it, and fits the final coefficients on dynamic data.
    original = type(model).error_reduction_ratio
    # 0.9.2 has no per-instance projection hook. Share its unchanged OFR loop
    # with an isolated globals dictionary, and strip the binding before export.
    local = FunctionType(original.__code__, {**original.__globals__, "_compute_err_slice": _release_err},
                         original.__name__, original.__defaults__)
    model.error_reduction_ratio = MethodType(local, model)
    from sysidentpy.parameter_estimation.estimators import LeastSquares
    from sysidentpy.utils.check_arrays import check_linear_dependence_rows
    from .release_qr import release_lstsq

    estimator = model.estimator
    def optimize(self, psi, y):
        check_linear_dependence_rows(psi)
        return release_lstsq(psi, y)

    if type(estimator) is LeastSquares:
        estimator.optimize = MethodType(optimize, estimator)
    try:
        return model.fit(**data)
    finally:
        del model.error_reduction_ratio
        if type(estimator) is LeastSquares:
            del estimator.optimize
