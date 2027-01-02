"""Cooperative release-model fitting for a single-threaded browser worker."""
from collections import Counter

import numpy as np

from pydaq.utils.multiobjective_identification import (
    ParetoPoint, ParetoResult, _group_equivalent_models, _static_branch, fit_family, nondominated,
)
from pydaq.utils.static_identification import static_range_issue


def finish_family(steps):
    while True:
        try:
            next(steps)
        except StopIteration as done:
            return done.value


def iter_evaluate_family(experiment, record, training, validation, curve, method, weights, *, settings=None,
                         structure=None):
    """Use native fits and scoring primitives, yielding before each candidate or validation.

    The desktop evaluates a complete family in one worker thread. The web worker
    must return to its event loop between candidates to observe a cancellation.
    Never publish an incomplete family or round objectives when ranking it.
    """
    from pydaq.utils.offline_identification import _score

    applied = record.command[training.start:validation.stop]
    if len(applied) and (issue := static_range_issue(curve.input_range, (np.min(applied), np.max(applied)))):
        raise ValueError(issue)
    if method == "ails":
        yield 0, weights.shape[1], "Estimating AILS coefficients"
        from .release_ails import fit_release_ails

        candidates, rejected = fit_release_ails(experiment, record, training, curve, method, weights,
                                                settings=settings, structure=structure)
    else:
        candidates, rejected = [], []
        for i in range(weights.shape[1]):
            yield i, weights.shape[1], "Selecting MERR terms"
            batch, errors = fit_family(experiment, record, training, curve, method, weights[:, i:i+1],
                                       settings=settings)
            candidates.extend(batch if i == 0 else batch[1:])
            rejected.extend(errors)
    static_train, static_validation = curve.indices()
    static_samples = curve.samples
    comparable = static_samples[static_validation]
    incl_gain = weights.shape[0] == 3
    points = []
    grouped = _group_equivalent_models(candidates)
    for index, (candidate, _, _, equivalents) in enumerate(grouped):
        yield index, len(grouped), "Evaluating dynamic and static validation"
        try:
            if validation.start - candidate.model.max_lag < training.stop:
                raise ValueError("Reserve common validation history at least as long as the model lags.")
            score, predicted = _score(record, candidate.model, validation)
            # Only the first training output is used to select the operating branch.
            static, gain, stability = _static_branch(candidate.model, static_samples[:, 0],
                                                     anchor=static_samples[static_train[0], 1],
                                                     incl_gain=incl_gain, cancelled=lambda: False)
            objectives = score, float(np.mean(np.abs(static[static_validation] - comparable[:, 1])))
            if incl_gain:
                objectives += (float(np.mean(np.abs(gain[static_validation] - comparable[:, 2]))),)
            if not all(np.isfinite(objectives)):
                raise ValueError("The validation errors are not finite.")
        except (ArithmeticError, RuntimeError, ValueError, NotImplementedError, np.linalg.LinAlgError) as exc:
            rejected.append((candidate.weights, str(exc)))
        else:
            training_error = static[static_train] - static_samples[static_train, 1]
            mae = float(np.mean(np.abs(training_error)))
            costs = next((member.training_costs for member in equivalents if member.training_costs), ())
            points.append(ParetoPoint(candidate, objectives, predicted, static, gain,
                                      tuple(member.weights for member in equivalents), stability, mae, costs))
    if not points:
        reasons = Counter(reason for _, reason in rejected)
        details = " ".join(f"({count}×) {reason}" for reason, count in reasons.most_common(3))
        raise ValueError(f"{method.upper()} · No model passed validation. {details} "
                         "Check the input–output response, static curve and model lags.")
    costs = np.array([point.objectives for point in points])
    front = nondominated(costs)
    span = max(np.ptp(static_samples[static_train, 1]), np.ptp(record.response[training]), 1e-12)
    scales = (1., span)
    if incl_gain:
        scales += (max(np.max(np.abs(static_samples[static_train, 2])),
                       span / np.ptp(static_samples[static_train, 0])),)
    suggestion = min(front, key=lambda index: (np.linalg.norm(costs[index] / scales),
                                               points[index].candidate.model.n_terms, index))
    return ParetoResult(tuple(points), front, suggestion, tuple(rejected), static_validation, validation)
