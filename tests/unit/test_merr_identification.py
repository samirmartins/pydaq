import numpy as np
import pytest
from sysidentpy.basis_function import Polynomial
from sysidentpy.model_structure_selection import MERR
from sysidentpy.parameter_estimation import LeastSquares
from sysidentpy.utils.save_load import load_model

from pydaq.system_identification import SystemIdentification, _save_fitted_model
from pydaq.utils.identification import IdentificationRecord


def test_merr_matches_sysidentpy_on_dynamic_training_and_measured_static_curve(tmp_path):
    rng = np.random.default_rng(7)
    x = rng.uniform(0.3, 1.0, 120)
    y = np.zeros_like(x)
    for index in range(1, len(x)):
        y[index] = 0.25 * y[index - 1] + 0.4 * x[index - 1] + 0.001 * np.sin(index)
    record = IdentificationRecord(
        x, y, np.arange(len(x)) * 0.04, 0, 90, len(x), (0.04, "simulation"), None
    )
    static = np.linspace(0.3, 1.0, 90)
    static_curve = tmp_path / "curve.dat"
    np.savetxt(static_curve, np.column_stack((static, 0.4 / 0.75 * static)))
    experiment = SystemIdentification(
        degree=1,
        inp_lag=1,
        out_lag=1,
        num_info_values=3,
        ext_lsq=False,
        selection_method="merr",
        method_options={"static_weight": 0.35},
        merr_static_curve=str(static_curve),
    )
    fit = experiment._fit_record(record)
    x_train, x_valid, y_train, y_valid = record.partitions()
    reference = MERR(
        weights=(0.65, 0.35),
        xlag=[1],
        ylag=[1],
        n_info_values=3,
        estimator=LeastSquares(),
        basis_function=Polynomial(degree=1),
    )
    reference.fit(X=x_train, y=y_train, X_static=static, y_static=0.4 / 0.75 * static)
    np.testing.assert_allclose(fit.prediction, reference.predict(X=x_valid, y=y_valid))
    np.testing.assert_array_equal(fit.model.final_model, reference.final_model)
    destination = tmp_path / "merr.syspy"
    _save_fitted_model(fit.model, destination)
    stored = load_model(file_name=str(destination))
    np.testing.assert_allclose(stored.predict(X=x_valid, y=y_valid), fit.prediction)

    np.savetxt(static_curve, np.column_stack((static[:-1], static[:-1])))
    with pytest.raises(ValueError, match="90.*89"):
        experiment._fit_record(record)


@pytest.mark.parametrize(
    "basis, message", [("polynomial", "static curve"), ("fourier", "Polynomial")]
)
def test_merr_refuses_missing_data_or_an_incompatible_basis(nidaq, basis, message):
    with pytest.raises(ValueError, match=message):
        SystemIdentification(selection_method="merr", basis=basis).system_identification_nidaq()
    assert not nidaq.tasks
