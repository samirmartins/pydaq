import numpy as np
import pytest
from sysidentpy.basis_function import Polynomial
from sysidentpy.model_structure_selection import ER, RMSS, UOFR, MetaMSS
from sysidentpy.parameter_estimation import LeastSquares

from pydaq.system_identification import SystemIdentification, _save_fitted_model
from pydaq.utils.identification import IdentificationRecord


@pytest.mark.parametrize(
    "selector, options",
    [
        (ER, {"n_perm": 12, "random_state": 42}),
        (MetaMSS, {"maxiter": 7, "n_agents": 8, "random_state": 42}),
        (RMSS, {"n_subsets": 5, "subset_size": 20, "resampling": "bootstrap", "random_state": 42}),
        (UOFR, {"sobolev_order": 0, "test_support": 5}),
    ],
)
def test_advanced_method_fits_predicts_and_exports(selector, options, tmp_path):
    from sysidentpy.utils.save_load import load_model

    rng = np.random.default_rng(43)
    command = rng.uniform(-0.4, 0.4, 90)
    response = np.zeros(len(command))
    for index in range(1, len(command)):
        response[index] = (
            0.25 * response[index - 1] + 0.4 * command[index - 1] + rng.normal(0, 0.002)
        )
    record = IdentificationRecord(
        command,
        response,
        np.arange(len(command)) * 0.04,
        0,
        65,
        len(command),
        (0.04, "simulation"),
        None,
    )
    experiment = SystemIdentification(
        degree=1,
        out_lag=1,
        inp_lag=1,
        num_info_values=3,
        ext_lsq=False,
        selection_method=selector.__name__.lower(),
        method_options=options,
    )
    fit = experiment._fit_record(record)
    shared = dict(ylag=[1], xlag=[1], basis_function=Polynomial(degree=1), estimator=LeastSquares())
    if selector in (RMSS, UOFR):
        shared.update(n_info_values=3, info_criteria="aic")
    direct = selector(**shared, **options)
    x_train, x_valid, y_train, y_valid = record.partitions()
    direct.fit(X=x_train, y=y_train)
    assert np.isfinite(fit.rrse)
    np.testing.assert_array_equal(fit.model.final_model, direct.final_model)
    np.testing.assert_allclose(fit.model.theta, direct.theta)
    model_path = tmp_path / "model.syspy"
    _save_fitted_model(fit.model, model_path)
    model = load_model(file_name=str(model_path))
    np.testing.assert_allclose(
        model.predict(X=x_valid, y=y_valid), direct.predict(X=x_valid, y=y_valid)
    )


@pytest.mark.parametrize(
    "options, message",
    [
        ({"selection_method": "metamss", "basis": "fourier"}, "MetaMSS.*Polynomial"),
        ({"selection_method": "er", "ext_lsq": True}, "ER.*extended least squares"),
        ({"selection_method": "uofr", "method_options": {"test_support": 4}}, "test_support.*odd"),
        ({"selection_method": "rmss", "method_options": {"resampling": "invalid"}}, "resampling"),
    ],
)
def test_advanced_methods_refuse_invalid_combinations_before_acquisition(nidaq, options, message):
    with pytest.raises(ValueError, match=message):
        SystemIdentification(**{"ext_lsq": False, **options}).system_identification_nidaq()
    assert not nidaq.tasks
