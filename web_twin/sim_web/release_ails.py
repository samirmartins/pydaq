"""Assemble small AILS least-squares products in v0.0.9 release order.

On ill-conditioned regressors, changing a few rounding units in a normal
equation can change the stability of a fitted equilibrium. Keep the pinned
estimator and release stability tests; only the products use portable order.
"""

import builtins
from types import FunctionType, SimpleNamespace

import numpy as np
from sysidentpy.multiobjective_parameter_estimation import estimators as _ails

from pydaq.utils.live_pareto import fit_pareto_preview
from pydaq.utils.multiobjective_identification import evaluate_family, fit_family
from .projection import fma, projected_column
from .release_qr import _apply, bidiagonalize


def _small_release_design(design):
    rows, cols = design.shape
    return (0 < cols < 32 and rows * cols * cols <= 200_000
            and design.dtype == np.float64 and design.flags.c_contiguous)


def _gram(design):
    columns = design.T.tolist()
    gram = np.empty((len(columns), len(columns)))
    for i, left in enumerate(columns):
        for j in range(i, len(columns)):
            dot = 0.
            for a, b in zip(left, columns[j], strict=True):
                dot = fma(a, b, dot)
            gram[i, j] = gram[j, i] = dot
    return gram


def _response(design, target):
    return np.asarray([[projected_column(design, target, j)] for j in range(design.shape[1])])


class _ReleaseTranspose:
    def __init__(self, design):
        self._design = design

    def dot(self, rhs):
        return self._design.T.dot(rhs)

    def __matmul__(self, rhs):
        lhs, rhs = self._design, np.asarray(rhs)
        if rhs.shape == lhs.shape and np.shares_memory(lhs, rhs):
            return _gram(lhs)
        if rhs.shape == (lhs.shape[0], 1):
            return _response(lhs, rhs)
        return lhs.T @ rhs


class _ReleaseRegressors(np.ndarray):
    def __matmul__(self, rhs):
        return self.view(np.ndarray) @ rhs

    @property
    def T(self):
        return _ReleaseTranspose(self.view(np.ndarray))


def _static_information(points, mapping, gain=None):
    regressors, covariance, response = _ails._static_information(points, mapping, gain)
    if not _small_release_design(regressors):
        return regressors, covariance, response
    target = points[:, :1] if gain is None else gain.reshape(-1, 1)
    return regressors, _gram(regressors), _response(regressors, target)


def _small_lstsq(matrix, target, rcond=None):
    rows, columns = matrix.shape
    if rows != columns or columns >= 32 or not columns:
        return np.linalg.lstsq(matrix, target, rcond=rcond)
    minimum = np.finfo(float).tiny / np.finfo(float).eps
    if any(peak and not minimum <= peak <= 1 / minimum for peak in
           (np.max(np.abs(matrix)), np.max(np.abs(target), initial=0.))):
        return np.linalg.lstsq(matrix, target, rcond=rcond)
    reduced, rhs, right = bidiagonalize(matrix, np.asarray(target).reshape(rows, -1))
    cutoff = np.finfo(float).eps * rows if rcond is None else rcond
    solution, residual, rank, singular = np.linalg.lstsq(reduced, rhs, rcond=cutoff)
    for k in reversed(range(len(right))):
        tau, vector = right[k]
        if tau:
            _apply(solution[k+1:], vector, tau)
    return (solution.ravel() if target.ndim == 1 else solution), residual, rank, singular


class _ReleaseNumPy:
    linalg = SimpleNamespace(lstsq=_small_lstsq)

    def __getattr__(self, name):
        return getattr(np, name)


def _local(function, bindings):
    copy = FunctionType(function.__code__, {**function.__globals__, **bindings}, function.__name__,
                        function.__defaults__, function.__closure__)
    copy.__kwdefaults__ = function.__kwdefaults__
    return copy


class _ReleaseAILS(_ails.AILS):
    # Use the original estimate loop without patching any process-wide numerics.
    estimate = _local(_ails.AILS.estimate, {"_static_information": _static_information, "np": _ReleaseNumPy()})

    def _build_dynamic_data(self, x, y):
        design, target = super()._build_dynamic_data(x, y)
        if _small_release_design(design):
            design = design.view(_ReleaseRegressors)
        return design, target


def _local_import(name, globals=None, locals=None, fromlist=(), level=0):
    if name == "sysidentpy.multiobjective_parameter_estimation" and "AILS" in (fromlist or ()) and level == 0:
        return SimpleNamespace(AILS=_ReleaseAILS)
    return builtins.__import__(name, globals, locals, fromlist, level)


# Pin this import to this web fit only. Desktop and concurrent ordinary fits
# retain the original estimator, grouping, and validation thresholds.
fit_release_ails = _local(fit_family, {"__builtins__": {**vars(builtins), "__import__": _local_import}})

evaluate_release_ails = _local(evaluate_family, {"fit_family": fit_release_ails})
fit_release_ails_preview = _local(fit_pareto_preview, {"evaluate_family": evaluate_release_ails})
