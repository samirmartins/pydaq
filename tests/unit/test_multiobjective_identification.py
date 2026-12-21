from dataclasses import replace

import numpy as np
import pytest
from sysidentpy.basis_function import Polynomial
from sysidentpy.model_structure_selection import FROLS, MERR
from sysidentpy.multiobjective_parameter_estimation import AILS
from sysidentpy.parameter_estimation import LeastSquares

from pydaq.get_model import GetModel
from pydaq.utils.identification import IdentificationRecord
from pydaq.utils.static_identification import StaticCurve


@pytest.fixture
def experiment_data():
    rng = np.random.default_rng(23)
    command = rng.uniform(.7, 3.8, 180)
    response = np.zeros_like(command)
    for k in range(1, len(response)):
        response[k] = .25*response[k-1] + .4*command[k-1] + .002*np.sin(k)
    record = IdentificationRecord(command, response, np.arange(len(command)) * .04,
                                 0, 108, 180, (.04, "simulation"), None)
    curve = StaticCurve.from_polynomial([0., .51, .013], .7, 3.8, 16)
    model = GetModel(degree=1, inp_lag=1, out_lag=1, num_info_values=3, ext_lsq=False)
    return model, record, curve


@pytest.mark.parametrize("count, goals", [(11, 2), (5, 2), (21, 3)])
def test_weight_grid_includes_extremes_and_has_the_planned_budget(count, goals):
    from pydaq.utils.multiobjective_identification import pareto_weights

    weights = pareto_weights(count, objectives=goals)
    assert weights.shape == (goals, count)
    np.testing.assert_allclose(weights.sum(axis=0), 1.)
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
    arguments = dict(ylag=[1], xlag=[1], n_info_values=3, estimator=LeastSquares(),
                     basis_function=Polynomial(degree=1))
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
        X=record.command[training, None], y=record.response[training, None],
        X_static=static[:, 0], y_static=static[:, 1], gain=static[:, 2] if gain else None,
        weighing_matrix=weights,
    )
    np.testing.assert_allclose([candidate.model.theta.ravel() for candidate in family[1:]], parameters)
    costs = np.array([candidate.training_costs for candidate in family[1:]]).T
    np.testing.assert_allclose(costs, outcomes[[0, 2, 1]] if gain else outcomes)


def test_dynamic_and_static_holdout_samples_leave_all_family_coefficients_unchanged(experiment_data):
    from pydaq.utils.multiobjective_identification import fit_family, pareto_weights

    experiment, record, curve = experiment_data
    training = slice(record.start, record.split)
    changed_response = record.response.copy()
    changed_response[record.split:] *= -7
    changed_static = curve.samples.copy()
    changed_static[curve.indices()[1], 1:] *= 2
    for method in ("merr", "ails"):
        reference, _ = fit_family(experiment, record, training, curve, method, pareto_weights(5))
        compared, _ = fit_family(experiment, replace(record, response=changed_response), training,
                                 StaticCurve(changed_static, "changed"), method, pareto_weights(5))
        assert len(reference) == len(compared)
        for old, new in zip(reference, compared):
            np.testing.assert_allclose(new.model.theta, old.model.theta)
