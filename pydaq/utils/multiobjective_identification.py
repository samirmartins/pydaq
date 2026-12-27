"""Generate polynomial model families with a shared dynamic training segment."""

from collections import Counter
from copy import copy
from dataclasses import dataclass
from math import isqrt

import numpy as np

from .identification import multiobjective_version_issue
from .offline_identification import SearchCancelled
from .static_identification import static_range_issue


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
        dynamic = np.linspace(1.0, 0.0, count)
        return np.vstack((dynamic, 1 - dynamic))
    if objectives != 3:
        raise ValueError("Use two or three objectives.")
    divisions = (isqrt(8 * count + 1) - 3) // 2
    if divisions < 1 or (divisions + 1) * (divisions + 2) // 2 != count:
        raise ValueError(
            "Use a triangular weight count (3, 6, 10, 15, 21, 28 or another complete grid)."
        )
    return (
        np.asarray(
            [
                (i, j, divisions - i - j)
                for i in range(divisions, -1, -1)
                for j in range(divisions - i, -1, -1)
            ],
            dtype=float,
        ).T
        / divisions
    )


def pareto_settings(draft, method):
    """Use the same polynomial structure settings for fitting, inspection and reports."""
    settings = dict(
        draft,
        basis="polynomial",
        basis_options={},
        method_options={},
        estimator="LeastSquares",
        estimator_options={},
        ext_lsq=False,
        merr_static_curve="",
    )
    if method == "merr":
        settings["selection_method"] = "merr"
    else:
        settings.update(selection_method="frols", information_criterion="aic")
    return settings


def fit_family(
    experiment,
    record,
    training,
    curve,
    method,
    weights,
    *,
    settings=None,
    structure=None,
    cancelled=lambda: False,
    progress=lambda *_: None,
):
    """Fit MERR structures or AILS coefficients without reading any held-out observations."""
    if issue := multiobjective_version_issue():
        raise ValueError(issue)
    if method not in {"merr", "ails"}:
        raise ValueError("Select MERR or AILS.")
    weights = np.asarray(weights, dtype=float)
    if (
        weights.ndim != 2
        or not weights.shape[1]
        or weights.shape[0] not in (2, 3)
        or not np.all(np.isfinite(weights) & (weights >= 0))
        or not np.allclose(weights.sum(axis=0), 1)
    ):
        raise ValueError("Each candidate needs nonnegative weights summing to one.")
    gain = weights.shape[0] == 3
    if gain and (method != "ails" or not curve.has_gain):
        raise ValueError("Three objectives require AILS and a static curve with gain values.")

    def check_stop():
        if cancelled():
            raise SearchCancelled()

    check_stop()
    x, y = record.command[training, None], record.response[training, None]
    if (
        len(x) != len(y)
        or len(x) < 2
        or not np.all(np.isfinite(x))
        or not np.all(np.isfinite(y))
        or np.ptp(x) <= 1e-12
        or np.ptp(y) <= 1e-12
    ):
        raise ValueError("Collect finite, varying dynamic input and output for training.")
    draft = experiment._comparison_settings(None) if settings is None else settings
    common = pareto_settings(draft, method)
    base = experiment._configured_model(
        dict(common, selection_method="frols", information_criterion="aic")
    )
    reference = base._estimate_model(x, y)
    family = [FamilyModel("reference", (), reference)]
    rejected = []

    if method == "ails":
        from sysidentpy.multiobjective_parameter_estimation import AILS

        check_stop()
        basis_model = reference if structure is None else structure
        if not np.any(basis_model.final_model >= 2000):
            raise ValueError(
                "AILS needs a polynomial structure containing an input term. "
                "Check the input–output response or use MERR to select a new structure."
            )
        estimator = AILS(
            final_model=basis_model.final_model.copy(), static_gain=gain, normalize=False
        )
        static = curve.samples[curve.indices()[0]]
        progress(0, weights.shape[1], "Estimating AILS coefficients")
        costs, _, coefficients, *_ = estimator.estimate(
            X=x,
            y=y,
            X_static=static[:, 0],
            y_static=static[:, 1],
            gain=static[:, 2] if gain else None,
            weighing_matrix=weights,
        )
        objective_order = [0, 2, 1] if gain else [0, 1]
        # AILS returns columns in regressor-space order. Keep the fitted model's selection order.
        columns = {tuple(term): index for index, term in enumerate(estimator.final_model)}
        selection_order = [
            columns[tuple(sorted(term, reverse=True))] for term in basis_model.final_model
        ]
        check_stop()
        for i, (row, theta) in enumerate(zip(weights.T, coefficients)):
            fitted = copy(basis_model)
            fitted.theta = theta[selection_order, None]
            family.append(FamilyModel(method, tuple(row), fitted, tuple(costs[objective_order, i])))
    else:
        paired = curve.pair_training(len(x))
        for index, row in enumerate(weights.T):
            check_stop()
            progress(index, weights.shape[1], "Selecting MERR terms")
            options = dict(
                common, selection_method="merr", method_options={"static_weight": float(row[1])}
            )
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


@dataclass(frozen=True)
class ParetoPoint:
    candidate: FamilyModel
    objectives: tuple
    dynamic_prediction: np.ndarray
    static_prediction: np.ndarray
    static_gain_prediction: np.ndarray | None
    equivalent_weights: tuple
    equilibrium_stability: tuple
    static_training_mae: float
    training_costs: tuple


@dataclass(frozen=True)
class ParetoResult:
    points: tuple[ParetoPoint, ...]
    front: tuple[int, ...]
    suggestion: int
    rejected: tuple
    static_indices: np.ndarray
    validation: slice

    @property
    def extremes(self):
        return {
            name: min(self.front, key=lambda index: self.points[index].objectives[axis])
            for axis, name in enumerate(("dynamic", "static"))
        }


def nondominated(objectives):
    """Return indices of points for which no other point improves without a loss."""
    values = np.asarray(objectives, dtype=float)
    if values.ndim != 2 or not len(values) or not np.all(np.isfinite(values)):
        raise ValueError("Pareto dominance needs finite comparable objective vectors.")
    better = values[:, None, :] < values[None, :, :]
    worse = values[:, None, :] > values[None, :, :]
    dominated = np.any(np.any(better, axis=2) & ~np.any(worse, axis=2), axis=0)
    return tuple(np.flatnonzero(~dominated).tolist())


def static_prediction(model, inputs, *, anchor, incl_gain=False, cancelled=lambda: False):
    """Follow the stable equilibrium branch anchored by a training operating point."""
    output, gains, _ = _static_branch(
        model, inputs, anchor=anchor, incl_gain=incl_gain, cancelled=cancelled
    )
    return output, gains


def _static_branch(model, inputs, *, anchor, incl_gain, cancelled):
    from sysidentpy.model_analysis import classify_stability, find_equilibria, linearize

    output, gains, statuses = [], [], []
    previous = anchor
    for voltage in inputs:
        if cancelled():
            raise SearchCancelled()
        equilibria = find_equilibria(model, input_value=float(voltage))
        roots = sorted(equilibria.values, key=lambda value: abs(value - previous))
        if not roots:
            raise ValueError(f"No isolated static equilibrium at {voltage:g} V.")
        # After choosing an initial stable root, reject a lost branch instead of jumping to a different one.
        for value in roots[:1] if output else roots:
            local = linearize(model, equilibrium=value, input_value=float(voltage))
            stability = classify_stability(local)
            if stability.status in {"asymptotically_stable", "no_output_dynamics"}:
                break
        else:
            raise ValueError(
                f"No stable equilibrium continues the selected branch at {voltage:g} V. "
                f"{stability.status.replace('_', ' ')} · {stability.reason}"
            )
        previous = value
        output.append(value)
        statuses.append(stability.status)
        if incl_gain:
            denominator = 1 - local.output_coefficients.sum()
            if abs(denominator) < 1e-10:
                raise ValueError(f"Static gain cannot be resolved at {voltage:g} V.")
            gains.append(local.input_coefficients.sum() / denominator)
    return np.array(output), np.array(gains) if incl_gain else None, tuple(statuses)


def _group_equivalent_models(family):
    groups = []
    for candidate in family:
        model = candidate.model
        order = sorted(range(model.n_terms), key=lambda index: tuple(model.final_model[index]))
        signature = model.final_model[order], model.theta[order]
        for _, codes, coefficients, members in groups:
            if np.array_equal(codes, signature[0]) and np.allclose(
                coefficients, signature[1], rtol=1e-9, atol=1e-11
            ):
                members.append(candidate)
                break
        else:
            groups.append((candidate, *signature, [candidate]))
    return groups


def evaluate_family(
    experiment,
    record,
    training,
    validation,
    curve,
    method,
    weights,
    *,
    settings=None,
    structure=None,
    cancelled=lambda: False,
    progress=lambda *_: None,
):
    """Evaluate a family on common dynamic and static validation samples."""
    from .offline_identification import _score

    applied = record.command[training.start : validation.stop]
    if len(applied) and (
        issue := static_range_issue(curve.input_range, (np.min(applied), np.max(applied)))
    ):
        raise ValueError(issue)
    candidates, rejected = fit_family(
        experiment,
        record,
        training,
        curve,
        method,
        weights,
        settings=settings,
        structure=structure,
        cancelled=cancelled,
        progress=progress,
    )
    static_train, static_validation = curve.indices()
    static_samples = curve.samples
    comparable = static_samples[static_validation]
    incl_gain = weights.shape[0] == 3
    points = []
    grouped = _group_equivalent_models(candidates)
    for index, (candidate, _, _, equivalents) in enumerate(grouped):
        if cancelled():
            raise SearchCancelled()
        progress(index, len(grouped), "Evaluating dynamic and static validation")
        try:
            if validation.start - candidate.model.max_lag < training.stop:
                raise ValueError(
                    "Reserve common validation history at least as long as the model lags."
                )
            score, predicted = _score(record, candidate.model, validation)
            # Only the first training output is used to select the operating branch.
            static, gain, stability = _static_branch(
                candidate.model,
                static_samples[:, 0],
                anchor=static_samples[static_train[0], 1],
                incl_gain=incl_gain,
                cancelled=cancelled,
            )
            objectives = score, float(np.mean(np.abs(static[static_validation] - comparable[:, 1])))
            if incl_gain:
                objectives += (float(np.mean(np.abs(gain[static_validation] - comparable[:, 2]))),)
            if not all(np.isfinite(objectives)):
                raise ValueError("The validation errors are not finite.")
        except (
            ArithmeticError,
            RuntimeError,
            ValueError,
            NotImplementedError,
            np.linalg.LinAlgError,
        ) as exc:
            rejected.append((candidate.weights, str(exc)))
        else:
            training_error = static[static_train] - static_samples[static_train, 1]
            mae = float(np.mean(np.abs(training_error)))
            costs = next(
                (member.training_costs for member in equivalents if member.training_costs), ()
            )
            points.append(
                ParetoPoint(
                    candidate,
                    objectives,
                    predicted,
                    static,
                    gain,
                    tuple(member.weights for member in equivalents),
                    stability,
                    mae,
                    costs,
                )
            )
    if cancelled():
        raise SearchCancelled()
    if not points:
        reasons = Counter(reason for _, reason in rejected)
        details = " ".join(f"({count}×) {reason}" for reason, count in reasons.most_common(3))
        raise ValueError(
            f"{method.upper()} · No model passed validation. {details} "
            "Check the input–output response, static curve and model lags."
        )
    costs = np.array([point.objectives for point in points])
    front = nondominated(costs)
    span = max(np.ptp(static_samples[static_train, 1]), np.ptp(record.response[training]), 1e-12)
    scales = (1.0, span)
    if incl_gain:
        scales += (
            max(
                np.max(np.abs(static_samples[static_train, 2])),
                span / np.ptp(static_samples[static_train, 0]),
            ),
        )
    suggestion = min(
        front,
        key=lambda index: (
            np.linalg.norm(costs[index] / scales),
            points[index].candidate.model.n_terms,
            index,
        ),
    )
    return ParetoResult(
        tuple(points), front, suggestion, tuple(rejected), static_validation, validation
    )


def score_selected_model(record, reserved_test, selected):
    """Evaluate only the selected frozen coefficients over the common test horizon."""
    from .offline_identification import _score

    return _score(record, selected.candidate.model, reserved_test)
