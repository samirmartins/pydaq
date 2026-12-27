import numpy as np
import pytest
from scipy.special import eval_legendre
from sysidentpy.basis_function import Legendre
from sysidentpy.model_structure_selection import FROLS
from sysidentpy.parameter_estimation import LeastSquares
from sysidentpy.utils.save_load import load_model

from pydaq import system_identification
from pydaq.system_identification import SystemIdentification
from pydaq.utils.identification import IdentificationRecord, regressor_count


@pytest.mark.parametrize("ensemble", [False, True])
def test_legendre_terms_reconstruct_the_regression_and_export(ensemble, tmp_path, monkeypatch):
    command = np.random.default_rng(12).uniform(-0.4, 0.4, 250)
    response = np.zeros_like(command)
    for k in range(1, len(command)):
        response[k] = (
            0.22 * response[k - 1] + 0.32 * eval_legendre(2, command[k - 1]) + 0.002 * np.sin(k)
        )
    record = IdentificationRecord(
        command,
        response,
        np.arange(len(command)) * 0.04,
        0,
        200,
        len(command),
        (0.04, "simulation"),
        None,
    )
    options = {"ensemble": ensemble, "include_bias": True}
    experiment = SystemIdentification(
        degree=2, out_lag=1, inp_lag=1, basis="legendre", basis_options=options, ext_lsq=False
    )
    fit = experiment._fit_record(record)
    direct = FROLS(
        xlag=[1],
        ylag=[1],
        n_info_values=6,
        estimator=LeastSquares(),
        basis_function=Legendre(degree=2, **options),
    )
    x_train, x_valid, y_train, y_valid = record.partitions()
    direct.fit(X=x_train, y=y_train)
    np.testing.assert_allclose(fit.prediction, direct.predict(X=x_valid, y=y_valid))
    np.testing.assert_allclose(fit.model.theta, direct.theta)
    assert regressor_count(1, 1, 2, basis="legendre", basis_options=options) == 5 + 2 * ensemble

    plotted = {}
    monkeypatch.setattr(
        system_identification,
        "plot_combined_results_with_metrics",
        lambda **data: plotted.update(data),
    )
    experiment._show_identification(record, fit)
    panel = plotted["model_panel"]
    assert not experiment._model_transfers()
    columns = []
    variables = {"x1(k-1)": x_train[:-1, 0], "y(k-1)": y_train[:-1, 0]}
    for label, _, _ in panel["err_rows"][1:]:
        if label == "1":
            column = np.ones(len(x_train) - 1)
        elif label in variables:
            column = variables[label]
        else:
            degree, name = label.removeprefix("Legendre P").split("(", 1)
            column = eval_legendre(int(degree), variables[name[:-1]])
        columns.append(column)
    matrix = np.column_stack(columns)
    lagged = np.column_stack((np.ones(len(command)), np.roll(response, 1), np.roll(command, 1)))
    actual = direct.basis_function.fit(
        lagged[: len(x_train)],
        1,
        [1],
        [1],
        "NARMAX",
        predefined_regressors=direct.pivv[: direct.n_terms],
    )
    np.testing.assert_allclose(matrix @ fit.model.theta, actual @ direct.theta)
    destination = tmp_path / "legendre.syspy"
    panel["save_model"](destination)
    loaded = load_model(file_name=str(destination))
    np.testing.assert_allclose(loaded.predict(X=x_valid, y=y_valid), fit.prediction)
