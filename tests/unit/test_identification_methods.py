import numpy as np
import pytest
from sysidentpy.basis_function import Polynomial
from sysidentpy.model_structure_selection import O2S, OIF, OOS, OSF
from sysidentpy.parameter_estimation import LeastSquares

from pydaq.system_identification import SystemIdentification, _save_fitted_model
from pydaq.utils.identification import IdentificationRecord


@pytest.fixture
def record():
    rng = np.random.default_rng(42)
    command = rng.uniform(-0.4, 0.4, 120)
    response = np.zeros(command.size)
    for k in range(1, command.size):
        response[k] = 0.25 * response[k - 1] + 0.4 * command[k - 1] + rng.normal(0, 0.003)
    return IdentificationRecord(
        command,
        response,
        np.arange(len(command)) * 0.04,
        0,
        85,
        len(command),
        (0.04, "simulation"),
        None,
    )


@pytest.mark.parametrize(
    "selector, parameters",
    [
        (OSF, {}),
        (OIF, {}),
        (OOS, {"max_search_depth": 2}),
        (O2S, {"max_search_depth": 3}),
    ],
    ids=["osf", "oif", "oos", "o2s"],
)
def test_floating_search_matches_sysidentpy_and_roundtrips(
    record, selector, parameters, request, tmp_path
):
    from sysidentpy.utils.save_load import load_model

    method = request.node.callspec.id
    x_train, x_valid, y_train, y_valid = record.partitions()
    reference = selector(
        xlag=[1, 2],
        ylag=[1, 2],
        n_info_values=4,
        estimator=LeastSquares(),
        basis_function=Polynomial(degree=1),
        **parameters,
    )
    reference.fit(X=x_train, y=y_train)
    experiment = SystemIdentification(
        degree=1,
        out_lag=2,
        inp_lag=2,
        num_info_values=4,
        ext_lsq=False,
        selection_method=method,
        method_options=parameters,
    )
    fit = experiment._fit_record(record)
    np.testing.assert_array_equal(fit.model.final_model, reference.final_model)
    np.testing.assert_allclose(fit.prediction, reference.predict(X=x_valid, y=y_valid))
    filename = tmp_path / "floating.syspy"
    _save_fitted_model(fit.model, filename)
    loaded = load_model(file_name=str(filename))
    np.testing.assert_allclose(fit.prediction, loaded.predict(X=x_valid, y=y_valid))


@pytest.mark.parametrize(
    "method, parameters",
    [
        ("oos", {"max_search_depth": 0}),
        ("osf", {"max_search_depth": 2}),
    ],
)
def test_floating_search_refuses_invalid_parameters_before_opening_a_device(
    nidaq, method, parameters
):
    with pytest.raises(ValueError, match="max_search_depth"):
        SystemIdentification(
            selection_method=method, method_options=parameters
        ).system_identification_nidaq()
    assert not nidaq.tasks
