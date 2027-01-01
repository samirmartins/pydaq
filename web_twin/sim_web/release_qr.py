"""Portable small-factor QR for least-squares fits from the v0.0.9 Linux release.

Equivalent dynamic regressors can give two Pareto candidates nearly identical
validation errors but quite different static errors. Preserve the arithmetic
order of the release's tall-matrix reduction, not a tolerance on dominance.
"""
import math

import numpy as np

from .projection import fma, projected_column


def _dot(column, vector, index, count):
    """Transpose-GEMV reduction for a contiguous Fortran column."""
    x, v = column.tolist(), vector.tolist()
    end = len(v) // 4 * 4
    total = 0.
    for start in range(0, end, 2048):
        block = min(start + 2048, end)
        lanes = [0.] * 4
        if index < count - count % 4:
            for i in range(start, block, 4):
                for j in range(4):
                    lanes[j] = fma(x[i + j], v[i + j], lanes[j])
        elif count % 2 and index == count - 1:
            for i in range(start, block):
                lanes[i % 4] += x[i] * v[i]
        else:
            for i in range(start, block):
                lanes[i % 2] += x[i] * v[i]
        total += (lanes[0] + lanes[2]) + (lanes[1] + lanes[3])
    tail = len(v) - end
    if tail == 1:
        return fma(x[end], v[end], total)
    if tail:
        rest = fma(x[end], v[end], x[end + 1] * v[end + 1])
        if tail == 3:
            rest = fma(x[end + 2], v[end + 2], rest)
        total += rest
    return total


def _apply(block, vector, tau):
    rows, cols = block.shape
    split = rows // 16 * 16
    for j in range(cols):
        column = block[:, j]
        factor = -tau * _dot(column, vector, j, cols)
        if factor:
            column[:split] = [fma(x, factor, current) for x, current in
                              zip(vector[:split], column[:split], strict=True)]
            column[split:] += factor * vector[split:]


def _reflect(x):
    alpha = float(x[0])
    norm = math.hypot(*x[1:])
    if not norm:
        return alpha, 0., np.r_[1., x[1:]]
    hi, lo = max(abs(alpha), norm), min(abs(alpha), norm)
    ratio = lo / hi
    beta = -math.copysign(hi * math.sqrt(1 + ratio * ratio), alpha)
    return beta, (beta - alpha) / beta, np.r_[1., (1 / (alpha - beta)) * x[1:]]


def reduce_qr(matrix, target):
    """Return the upper factor and Q-transposed target without mutating either input."""
    a = np.array(matrix, dtype=float, order="F", copy=True)
    b = np.asarray(target, dtype=float).reshape(len(a), -1).copy(order="F")
    for k in range(a.shape[1]):
        beta, tau, vector = _reflect(a[k:, k])
        if not tau:
            continue
        a[k, k] = beta
        _apply(a[k:, k + 1:], vector, tau)
        _apply(b[k:], vector, tau)
    n = a.shape[1]
    return np.triu(a[:n]), b[:n]


def bidiagonalize(upper, projected):
    """Apply release-order left/right reflectors; retain right factors for restoration."""
    a = upper.copy(order="F")
    target = projected.copy(order="F")
    n = len(a)
    d, e = np.zeros(n), np.zeros(n - 1)
    right = []
    for k in range(n):
        d[k], tau, vector = _reflect(a[k:, k])
        if tau:
            _apply(a[k:, k+1:], vector, tau)
            _apply(target[k:], vector, tau)
        if k + 1 == n:
            break
        e[k], tau, vector = _reflect(a[k, k+1:])
        right.append((tau, vector))
        if tau:
            block = a[k+1:, k+1:]
            work = np.array([projected_column(block.T, vector, j) for j in range(len(block))])
            split = len(work) // 16 * 16
            for i, v in enumerate(vector):
                factor = -tau * v
                column = block[:, i]
                column[:split] = [fma(x, factor, current) for x, current in
                                  zip(work[:split], column[:split], strict=True)]
                column[split:] += factor * work[split:]
    return np.diag(d) + np.diag(e, 1), target, right


def release_lstsq(matrix, target):
    """Keep the original rank cutoff when solving the smaller triangular problem."""
    rows, cols = matrix.shape
    # Outside the small, unblocked, overdetermined regime use the normal LAPACK path.
    if rows < 2 * cols or cols >= 32 or not cols:
        return np.linalg.lstsq(matrix, target, rcond=None)[0]
    # DGELSD rescales extreme magnitudes before reduction. Keep that path for
    # underflow/overflow cases rather than overflowing a Householder reciprocal.
    safe_min = np.finfo(float).tiny / np.finfo(float).eps
    if any(peak and not safe_min <= peak <= 1 / safe_min for peak in
           (np.max(np.abs(matrix)), np.max(np.abs(target),initial=0.))):
        return np.linalg.lstsq(matrix, target, rcond=None)[0]
    upper, projected = reduce_qr(matrix, target)
    reduced, rhs, right = bidiagonalize(upper, projected)
    result = np.linalg.lstsq(reduced, rhs, rcond=np.finfo(float).eps * max(matrix.shape))[0]
    for k in reversed(range(len(right))):
        tau, vector = right[k]
        if tau:
            _apply(result[k+1:], vector, tau)
    return result.ravel() if target.ndim == 1 else result
