from dataclasses import replace

import numpy as np
import pytest
from sysidentpy.basis_function import Polynomial
from sysidentpy.model_structure_selection import FROLS, MERR
from sysidentpy.multiobjective_parameter_estimation import AILS
from sysidentpy.parameter_estimation import LeastSquares

from pydaq.system_identification import SystemIdentification
from pydaq.utils.identification import IdentificationRecord
from pydaq.utils.static_identification import StaticCurve


@pytest.fixture
def experiment_data():
    rng = np.random.default_rng(23)
    command = rng.uniform(0.7, 3.8, 180)
    response = np.zeros_like(command)
    for k in range(1, len(response)):
        response[k] = 0.25 * response[k - 1] + 0.4 * command[k - 1] + 0.002 * np.sin(k)
    record = IdentificationRecord(
        command, response, np.arange(len(command)) * 0.04, 0, 108, 180, (0.04, "simulation"), None
    )
    curve = StaticCurve.from_polynomial([0.0, 0.51, 0.013], 0.7, 3.8, 16)
    model = SystemIdentification(degree=1, inp_lag=1, out_lag=1, num_info_values=3, ext_lsq=False)
    return model, record, curve


@pytest.mark.parametrize("count, goals", [(10, 2), (5, 2), (21, 3)])
def test_weight_grid_includes_extremes_and_has_the_planned_budget(count, goals):
    from pydaq.utils.multiobjective_identification import pareto_weights

    weights = pareto_weights(count, objectives=goals)
    assert weights.shape == (goals, count)
    np.testing.assert_allclose(weights.sum(axis=0), 1.0)
    assert all(any(np.allclose(target, column) for column in weights.T) for target in np.eye(goals))


def test_merr_family_matches_direct_fixed_weight_fits_and_frols(experiment_data):
    from pydaq.utils.multiobjective_identification import fit_family, pareto_weights

    experiment, record, curve = experiment_data
    weights = pareto_weights(5)
    training = slice(record.start, record.split)
    family, rejected = fit_family(experiment, record, training, curve, "merr", weights)
    assert not rejected
    x, y = record.command[training, None], record.response[training, None]
    static = curve.pair_training(len(x))
    arguments = dict(
        ylag=[1],
        xlag=[1],
        n_info_values=3,
        estimator=LeastSquares(),
        basis_function=Polynomial(degree=1),
    )
    baseline = FROLS(**arguments).fit(X=x, y=y)
    np.testing.assert_allclose(family[0].model.theta, baseline.theta)
    assert family[0].method == "reference"
    for result in family[1:]:
        direct = MERR(**arguments, weights=result.weights)
        direct.fit(X=x, y=y, X_static=static[:, 0], y_static=static[:, 1])
        np.testing.assert_allclose(result.model.theta, direct.theta)
        np.testing.assert_array_equal(result.model.final_model, direct.final_model)


@pytest.mark.parametrize("gain", [False, True])
def test_ails_weights_and_returned_costs_match_the_pinned_library(experiment_data, gain):
    from pydaq.utils.multiobjective_identification import fit_family, pareto_weights

    experiment, record, curve = experiment_data
    training = slice(record.start, record.split)
    weights = pareto_weights(21 if gain else 5, objectives=3 if gain else 2)
    family, rejected = fit_family(experiment, record, training, curve, "ails", weights)
    assert not rejected
    baseline = family[0].model
    direct = AILS(final_model=baseline.final_model, static_gain=gain, normalize=False)
    static = curve.samples[curve.indices()[0]]
    outcomes, _, parameters, *_ = direct.estimate(
        X=record.command[training, None],
        y=record.response[training, None],
        X_static=static[:, 0],
        y_static=static[:, 1],
        gain=static[:, 2] if gain else None,
        weighing_matrix=weights,
    )
    for candidate, values in zip(family[1:], parameters):
        coefficients = dict(zip(map(tuple, direct.final_model), values))
        expected = [coefficients[tuple(term)] for term in candidate.model.final_model]
        np.testing.assert_allclose(candidate.model.theta.ravel(), expected)
    # Pure dynamic AILS and the least-squares reference use the same structure.
    x, y = record.command[:, None], record.response[:, None]
    np.testing.assert_allclose(
        family[1].model.predict(X=x, y=y), baseline.predict(X=x, y=y), atol=1e-9
    )
    costs = np.array([candidate.training_costs for candidate in family[1:]]).T
    np.testing.assert_allclose(costs, outcomes[[0, 2, 1]] if gain else outcomes)


def test_dynamic_and_static_holdout_samples_leave_all_family_coefficients_unchanged(
    experiment_data,
):
    from pydaq.utils.multiobjective_identification import fit_family, pareto_weights

    experiment, record, curve = experiment_data
    training = slice(record.start, record.split)
    changed_response = record.response.copy()
    changed_response[record.split :] *= -7
    changed_static = curve.samples.copy()
    changed_static[curve.indices()[1], 1:] *= 2
    for method in ("merr", "ails"):
        reference, _ = fit_family(experiment, record, training, curve, method, pareto_weights(5))
        compared, _ = fit_family(
            experiment,
            replace(record, response=changed_response),
            training,
            StaticCurve(changed_static, "changed"),
            method,
            pareto_weights(5),
        )
        assert len(reference) == len(compared)
        for old, new in zip(reference, compared):
            np.testing.assert_allclose(new.model.theta, old.model.theta)


def test_pareto_front_keeps_tradeoffs_and_removes_points_dominated_in_all_objectives():
    from pydaq.utils.multiobjective_identification import nondominated

    costs = [[1, 3, 1], [2, 2, 1], [3, 1, 1], [3, 3, 1], [2, 2, 2], [1, 3, 0.5]]
    assert nondominated(costs) == (1, 2, 5)


def test_model_curve_follows_its_selected_stable_branch():
    from types import SimpleNamespace

    from pydaq.utils.multiobjective_identification import static_prediction

    # y(k) = 1.5*y(k-1) - 0.5*y(k-1)^3 + 0.01*u(k-1)
    model = SimpleNamespace(
        model_type="NARMAX",
        n_inputs=1,
        basis_function=Polynomial(degree=3),
        final_model=np.array([[1001, 0, 0], [1001, 1001, 1001], [2001, 0, 0]]),
        theta=np.array([[1.5], [-0.5], [0.01]]),
    )
    inputs = np.linspace(0.0, 0.5, 5)
    high, high_gain = static_prediction(model, inputs, anchor=1.0, incl_gain=True)
    low, _ = static_prediction(model, inputs, anchor=-1.0)
    assert np.all(high > 0.99)
    assert np.all(low < -0.99)
    np.testing.assert_allclose(high, 1.5 * high - 0.5 * high**3 + 0.01 * inputs)
    assert high_gain[0] == pytest.approx(0.01)


@pytest.mark.parametrize("method", ["merr", "ails"])
def test_changing_the_dynamic_test_changes_only_the_selected_test_score(
    experiment_data, method, tmp_path
):
    from sysidentpy.utils.save_load import load_model

    from pydaq.system_identification import _save_fitted_model
    from pydaq.utils.multiobjective_identification import (
        evaluate_family,
        pareto_weights,
        score_selected_model,
    )
    from pydaq.utils.offline_identification import offline_partition

    experiment, record, curve = experiment_data
    parts = offline_partition(record, (60, 20, 20), lag=1)
    weights = pareto_weights(5)
    first = evaluate_family(
        experiment, record, parts.training, parts.validation_score, curve, method, weights
    )
    changed = record.response.copy()
    changed[parts.test_score] *= -3
    second = evaluate_family(
        experiment,
        replace(record, response=changed),
        parts.training,
        parts.validation_score,
        curve,
        method,
        weights,
    )
    assert first.front == second.front and first.suggestion == second.suggestion
    np.testing.assert_allclose(
        [p.objectives for p in first.points], [p.objectives for p in second.points]
    )
    chosen = first.points[first.suggestion]
    test, _ = score_selected_model(record, parts.test_score, chosen)
    modified_test, _ = score_selected_model(
        replace(record, response=changed), parts.test_score, chosen
    )
    assert modified_test > test
    path = tmp_path / "pareto.syspy"
    _save_fitted_model(chosen.candidate.model, path)
    loaded = load_model(file_name=str(path))
    lag = loaded.max_lag
    starting = parts.validation_score.start
    x = record.command[starting - lag : parts.validation_score.stop, None]
    y = record.response[starting - lag : starting, None]
    np.testing.assert_allclose(loaded.predict(X=x, y=y).ravel()[lag:], chosen.dynamic_prediction)


@pytest.mark.parametrize(
    "count, dimension, message",
    [
        (1, 2, "two weight"),
        (10, 4, "two or three"),
        (5, 3, "triangular"),
    ],
)
def test_invalid_pareto_grids(count, dimension, message):
    from pydaq.utils.multiobjective_identification import pareto_weights

    with pytest.raises(ValueError, match=message):
        pareto_weights(count, objectives=dimension)


def test_reject_invalid_models_weights_and_static_domains(experiment_data):
    from types import SimpleNamespace

    from pydaq.utils.multiobjective_identification import (
        evaluate_family,
        fit_family,
        nondominated,
        pareto_weights,
    )
    from pydaq.utils.offline_identification import SearchCancelled

    experiment, record, curve = experiment_data
    train, valid = slice(0, 108), slice(109, 180)
    weights = pareto_weights(3)
    args = experiment, record, train, curve
    with pytest.raises(ValueError, match="MERR or AILS"):
        fit_family(*args, "frols", weights)
    with pytest.raises(ValueError, match="nonnegative"):
        fit_family(*args, "merr", weights * 2)
    with pytest.raises(ValueError, match="Three objectives"):
        fit_family(*args, "merr", pareto_weights(3, objectives=3))
    with pytest.raises(SearchCancelled):
        fit_family(*args, "ails", weights, cancelled=lambda: True)
    with pytest.raises(ValueError, match="varying"):
        fit_family(experiment, replace(record, command=np.ones(180)), train, curve, "ails", weights)
    with pytest.raises(ValueError, match="input term"):
        fit_family(
            *args, "ails", weights, structure=SimpleNamespace(final_model=np.array([[1001]]))
        )
    with pytest.raises(ValueError, match="finite"):
        nondominated([[1.0, np.nan]])
    narrow = StaticCurve.from_polynomial([0.0, 0.5], 1.0, 2.0, 8)
    with pytest.raises(ValueError, match="cover"):
        evaluate_family(experiment, record, train, valid, narrow, "ails", weights)
    with pytest.raises(ValueError, match="validation history"):
        evaluate_family(experiment, record, train, slice(108, 180), curve, "ails", weights)


def test_pareto_explains_multiple_rejection_causes(experiment_data, monkeypatch):
    from pydaq.utils import multiobjective_identification as pareto
    from pydaq.utils import offline_identification

    experiment, record, curve = experiment_data
    reasons = iter(["Diverged.", "Unstable."])

    def reject(*args):
        raise ValueError(next(reasons, "Diverged."))

    monkeypatch.setattr(offline_identification, "_score", reject)
    with pytest.raises(ValueError, match="AILS.*Diverged.*Unstable"):
        pareto.evaluate_family(
            experiment,
            record,
            slice(0, 108),
            slice(109, 180),
            curve,
            "ails",
            pareto.pareto_weights(3),
        )


def test_merr_keeps_valid_candidates_when_a_weight_fails(experiment_data, monkeypatch):
    from pydaq.utils.multiobjective_identification import fit_family, pareto_weights

    experiment, record, curve = experiment_data
    original = SystemIdentification._estimate_model

    def fit(self, *args):
        if self.selection_method == "merr" and self.method_options["static_weight"] == 0.5:
            raise np.linalg.LinAlgError("singular")
        return original(self, *args)

    monkeypatch.setattr(SystemIdentification, "_estimate_model", fit)
    family, rejected = fit_family(
        experiment, record, slice(0, 108), curve, "merr", pareto_weights(3)
    )
    assert rejected == [((0.5, 0.5), "singular")]
    assert [entry.method for entry in family] == ["reference", "merr", "merr"]


def test_live_preview_predictions_match_direct_free_run_and_reject_short_windows(experiment_data):
    from types import SimpleNamespace

    from pydaq.utils.live_pareto import fit_pareto_preview

    experiment, record, curve = experiment_data
    setup = SimpleNamespace(method="ails", curve=None, preview_count=5)
    with pytest.raises(ValueError, match="static curve"):
        fit_pareto_preview(experiment, record, {}, setup)
    setup.curve = curve
    with pytest.raises(ValueError, match="Waiting"):
        fit_pareto_preview(experiment, replace(record, end=110), {}, setup)
    fit = fit_pareto_preview(experiment, record, {}, setup)
    with pytest.raises(IndexError):
        fit.select(-1)
    for index in fit.result.front:
        selected = fit.select(index)
        model = selected.model
        start = selected.result.validation.start - model.max_lag
        prediction = model.predict(
            X=record.command[start:, None], y=record.response[start : start + model.max_lag, None]
        )
        np.testing.assert_allclose(selected.prediction, prediction[model.max_lag :])


def test_evaluate_family_scores_static_and_gain_with_mae(experiment_data):
    from pydaq.utils.multiobjective_identification import evaluate_family, pareto_weights

    experiment, record, curve = experiment_data
    result = evaluate_family(
        experiment,
        record,
        slice(0, 108),
        slice(109, 180),
        curve,
        "ails",
        pareto_weights(6, objectives=3),
    )
    train_idx, valid_idx = curve.indices()
    for point in result.points:
        static_err = point.static_prediction[valid_idx] - curve.samples[valid_idx, 1]
        gain_err = point.static_gain_prediction[valid_idx] - curve.samples[valid_idx, 2]
        train_err = point.static_prediction[train_idx] - curve.samples[train_idx, 1]
        assert point.objectives[1] == pytest.approx(float(np.mean(np.abs(static_err))))
        assert point.objectives[2] == pytest.approx(float(np.mean(np.abs(gain_err))))
        assert point.static_training_mae == pytest.approx(float(np.mean(np.abs(train_err))))
