"""Unsupported portability cases retain the pinned estimator's behavior."""
import math

import numpy as np
import pytest

from virtual_lab.sim_web import release_ails


@pytest.mark.parametrize("matrix,target,rcond", [
    (np.arange(15, dtype=float).reshape(5, 3), np.arange(5, dtype=float), None),
    (np.eye(32), np.arange(32, dtype=float).reshape(-1, 1), None),
    (np.empty((0, 0)), np.empty(0), None),
    (np.diag([1e-300, 2e-300]), np.array([1e-300, 2e-300]), None),
    (np.diag([1e300, 2e300]), np.array([[1e300], [2e300]]), 1e-9),
    (np.eye(2), np.array([1e-300, 2e-300]), None),
])
def test_unsupported_solve_uses_numpy_and_preserves_result_shape(matrix, target, rcond, monkeypatch):
    def forbid_portable_order(*_args):
        pytest.fail("The release-order solve must not receive unsupported matrices.")

    monkeypatch.setattr(release_ails, "bidiagonalize", forbid_portable_order)
    native = np.linalg.lstsq(matrix, target, rcond=rcond)
    portable = release_ails._small_lstsq(matrix, target, rcond=rcond)
    for actual, expected in zip(portable, native, strict=True):
        np.testing.assert_array_equal(actual, expected)


def test_small_reduced_rank_system_respects_the_explicit_cutoff_and_vector_shape():
    matrix = np.array([[3.0, 0.1, 0.5], [0.0, 1e-10, 0.4], [0.0, 0.0, 1e-10]])
    target = np.array([1.0, 2.0, 3.0])
    actual, residual, rank, singular = release_ails._small_lstsq(matrix, target, rcond=1e-5)
    expected = np.linalg.lstsq(matrix, target, rcond=1e-5)
    assert actual.shape == target.shape
    assert rank == expected[2] == 2
    np.testing.assert_allclose(actual, expected[0], atol=1e-14, rtol=0)
    np.testing.assert_array_equal(residual, expected[1])
    np.testing.assert_allclose(singular, expected[3], atol=1e-14, rtol=0)


def test_wide_pinned_estimator_keeps_the_original_dynamic_and_static_products():
    # Equilibrium combines the lagged regressors, but the dynamic model still solves 33 coefficients.
    terms = np.array([[0], *[[1000 + i] for i in range(1, 17)], *[[2000 + i] for i in range(1, 17)]])
    native_type = release_ails._ails.AILS
    cfg = dict(static_gain=False, static_function=True, final_model=terms)
    rng = np.random.default_rng(42)
    excitation = rng.normal(size=(350, 1))
    output = 0.34 * np.roll(excitation, 1, axis=0) + 0.04 * rng.normal(size=(350, 1))
    operating_input = np.linspace(-0.5, 0.5, 20)
    data = dict(X=excitation, y=output, y_static=0.34 * operating_input,
                X_static=operating_input, weighing_matrix=np.array([[0.5, 1.0], [0.5, 0.0]]))
    native = native_type(**cfg)
    web = release_ails._ReleaseAILS(**cfg)
    reference = native.estimate(**data)
    result = web.estimate(**data)
    assert all(np.isfinite(np.asarray(output)).all() for output in result)
    for actual, expected in zip(result, reference, strict=True):
        np.testing.assert_array_equal(actual, expected)
    assert type(web.build_psi(excitation, output)) is np.ndarray


def test_only_the_targeted_import_and_matrix_products_are_intercepted():
    scoped = release_ails._local_import("sysidentpy.multiobjective_parameter_estimation", fromlist=("AILS",))
    assert scoped.AILS is release_ails._ReleaseAILS
    assert release_ails._local_import("math", fromlist=("sin",)) is math
    from sysidentpy.multiobjective_parameter_estimation import AILS

    assert AILS is release_ails._ails.AILS and AILS is not scoped.AILS
    design = np.arange(8, dtype=float).reshape(4, 2)
    wrapped = design.view(release_ails._ReleaseRegressors)
    rhs = np.array([1.0, -2.0])
    multiple_targets = np.eye(4)
    np.testing.assert_array_equal(wrapped @ rhs, design @ rhs)
    np.testing.assert_array_equal(wrapped.T @ multiple_targets, design.T @ multiple_targets)
    np.testing.assert_array_equal(wrapped.T.dot(multiple_targets), design.T.dot(multiple_targets))
