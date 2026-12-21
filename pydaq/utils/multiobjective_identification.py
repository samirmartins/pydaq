"""Generate polynomial model families with a shared dynamic training segment."""

from copy import copy
from dataclasses import dataclass
from math import isqrt

import numpy as np

from .offline_identification import SearchCancelled


@dataclass(frozen=True)
class FamilyModel:
    method: str
    weights: tuple
    model: object
    training_costs: tuple = ()


def pareto_weights(count, *, objectives=2):
    """Return weight columns ordered from the dynamic to the static extremes."""
    if type(count) is not int or count < 2:
        raise ValueError("Use at least two weight combinations.")
    if objectives == 2:
        dynamic = np.linspace(1., 0., count)
        return np.vstack((dynamic, 1 - dynamic))
    if objectives != 3:
        raise ValueError("Use two or three objectives.")
    divisions = (isqrt(8 * count + 1) - 3) // 2
    if divisions < 1 or (divisions + 1) * (divisions + 2) // 2 != count:
        raise ValueError("Use a triangular weight count (3, 6, 10, 15, 21, 28 or another complete grid).")
    return np.asarray([(i, j, divisions - i - j) for i in range(divisions, -1, -1)
                       for j in range(divisions - i, -1, -1)], dtype=float).T / divisions


def fit_family(experiment, record, training, curve, method, weights, *, settings=None, structure=None,
               cancelled=lambda: False, progress=lambda *_: None):
    """Fit MERR structures or AILS coefficients without reading any held-out observations."""
    if method not in {"merr", "ails"}:
        raise ValueError("Select MERR or AILS.")
    weights = np.asarray(weights, dtype=float)
    if (weights.ndim != 2 or not weights.shape[1] or weights.shape[0] not in (2, 3)
            or not np.all(np.isfinite(weights) & (weights >= 0)) or not np.allclose(weights.sum(axis=0), 1)):
        raise ValueError("Each candidate needs nonnegative weights summing to one.")
    gain = weights.shape[0] == 3
    if gain and (method != "ails" or not curve.has_gain):
        raise ValueError("Three objectives require AILS and a static curve with gain values.")

    def check_stop():
        if cancelled():
            raise SearchCancelled()

    check_stop()
    x, y = record.command[training, None], record.response[training, None]
    if (len(x) != len(y) or len(x) < 2 or not np.all(np.isfinite(x)) or not np.all(np.isfinite(y))
            or np.ptp(x) <= 1e-12 or np.ptp(y) <= 1e-12):
        raise ValueError("Collect finite, varying dynamic input and output for training.")
    draft = experiment._comparison_settings(None) if settings is None else settings
    common = dict(draft, basis="polynomial", basis_options={}, method_options={},
                  estimator="LeastSquares", estimator_options={}, ext_lsq=False)
    base = experiment._configured_model(dict(common, selection_method="frols", information_criterion="aic"))
    reference = base._estimate_model(x, y)
    family = [FamilyModel("reference", (), reference)]
    rejected = []

    if method == "ails":
        from sysidentpy.multiobjective_parameter_estimation import AILS

        check_stop()
        basis_model = reference if structure is None else structure
        if not np.any(basis_model.final_model >= 2000):
            raise ValueError("AILS needs a polynomial structure containing an input term.")
        estimator = AILS(final_model=basis_model.final_model.copy(), static_gain=gain, normalize=False)
        static = curve.samples[curve.indices()[0]]
        progress(0, weights.shape[1], "Estimating AILS coefficients")
        costs, _, coefficients, *_ = estimator.estimate(
            X=x, y=y, X_static=static[:, 0], y_static=static[:, 1],
            gain=static[:, 2] if gain else None, weighing_matrix=weights,
        )
        objective_order = [0, 2, 1] if gain else [0, 1]
        check_stop()
        for i, (row, theta) in enumerate(zip(weights.T, coefficients)):
            fitted = copy(basis_model)
            fitted.theta = theta.reshape(-1, 1)
            family.append(FamilyModel(method, tuple(row), fitted, tuple(costs[objective_order, i])))
    else:
        paired = curve.pair_training(len(x))
        for index, row in enumerate(weights.T):
            check_stop()
            progress(index, weights.shape[1], "Selecting MERR terms")
            options = dict(common, selection_method="merr", method_options={"static_weight": float(row[1])})
            model = experiment._configured_model(options)
            model._merr_frozen_curve = paired
            try:
                fitted = model._estimate_model(x, y)
            except (ArithmeticError, RuntimeError, ValueError, np.linalg.LinAlgError) as exc:
                rejected.append((tuple(row), str(exc)))
            else:
                family.append(FamilyModel(method, tuple(row), fitted))
    check_stop()
    return family, rejected
