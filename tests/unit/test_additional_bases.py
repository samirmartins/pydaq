from dataclasses import replace

import numpy as np
import pytest
from scipy.special import eval_hermite, eval_hermitenorm, eval_laguerre
from sysidentpy import basis_function
from sysidentpy.model_structure_selection import FROLS
from sysidentpy.parameter_estimation import LeastSquares
from sysidentpy.utils.save_load import load_model

from pydaq import system_identification
from pydaq.system_identification import SystemIdentification, _save_fitted_model
from pydaq.utils.identification import IdentificationRecord, regressor_count


@pytest.fixture
def experiment_record():
    command = np.random.default_rng(5).uniform(0.8, 3.4, 130)
    response = np.zeros_like(command)
    for index in range(1, len(command)):
        response[index] = (
            0.18 * response[index - 1] + 0.25 * command[index - 1] + 0.025 * command[index - 1] ** 2
        )
    return IdentificationRecord(
        command,
        response,
        np.arange(len(command)) * 0.01,
        0,
        95,
        len(command),
        (0.01, "simulation"),
        None,
    )


@pytest.mark.parametrize(
    "name, symbol, evaluate",
    [
        ("Hermite", "H", eval_hermite),
        ("HermiteNormalized", "He", eval_hermitenorm),
        ("Laguerre", "L", eval_laguerre),
    ],
)
def test_named_polynomial_bases_match_sysidentpy(
    experiment_record, name, symbol, evaluate, tmp_path, monkeypatch
):
    record = experiment_record
    options = {"include_bias": True, "ensemble": False}
    experiment = SystemIdentification(
        degree=2,
        out_lag=1,
        inp_lag=1,
        num_info_values=5,
        basis=name.lower(),
        basis_options=options,
        ext_lsq=False,
    )
    fit = experiment._fit_record(record)
    reference = FROLS(
        ylag=[1],
        xlag=[1],
        n_info_values=5,
        estimator=LeastSquares(),
        basis_function=getattr(basis_function, name)(degree=2, **options),
    )
    x_train, x_valid, y_train, y_valid = record.partitions()
    reference.fit(X=x_train, y=y_train)
    np.testing.assert_allclose(fit.prediction, reference.predict(X=x_valid, y=y_valid))
    shown = {}
    monkeypatch.setattr(
        system_identification,
        "plot_combined_results_with_metrics",
        lambda **parameters: shown.update(parameters),
    )
    experiment._show_identification(record, fit)
    columns = []
    for label, _, _ in shown["model_panel"]["err_rows"][1:]:
        if label == "1":
            columns.append(np.ones(len(x_train) - 1))
            continue
        degree, lag = label.removeprefix(f"{name} {symbol}").split("(", 1)
        series = x_train if lag.startswith("x1") else y_train
        columns.append(evaluate(int(degree), series[:-1, 0]))
    lagged = np.column_stack(
        (np.ones(len(x_train)), np.roll(y_train[:, 0], 1), np.roll(x_train[:, 0], 1))
    )
    matrix = reference.basis_function.fit(
        lagged, 1, [1], [1], predefined_regressors=reference.pivv[: reference.n_terms]
    )
    np.testing.assert_allclose(np.column_stack(columns), matrix)
    filename = tmp_path / "model.syspy"
    _save_fitted_model(fit.model, filename)
    model = load_model(file_name=str(filename))
    np.testing.assert_allclose(model.predict(X=x_valid, y=y_valid), fit.prediction)


def test_bilinear_terms_have_the_same_columns_as_sysidentpy(experiment_record, tmp_path):
    record = experiment_record
    experiment = SystemIdentification(
        degree=2, out_lag=2, inp_lag=2, num_info_values=5, basis="bilinear", ext_lsq=False
    )
    fit = experiment._fit_record(record)
    reference = FROLS(
        ylag=[1, 2],
        xlag=2,
        n_info_values=5,
        estimator=LeastSquares(),
        basis_function=basis_function.Bilinear(degree=2),
    )
    x_train, x_valid, y_train, y_valid = record.partitions()
    reference.fit(X=x_train, y=y_train)
    assert regressor_count(2, 2, 2, basis="bilinear") == len(reference.regressor_code)
    np.testing.assert_array_equal(fit.model.final_model, reference.final_model)
    np.testing.assert_allclose(fit.prediction, reference.predict(X=x_valid, y=y_valid))
    destination = tmp_path / "bilinear.syspy"
    _save_fitted_model(fit.model, destination)
    np.testing.assert_allclose(
        load_model(file_name=str(destination)).predict(X=x_valid, y=y_valid), fit.prediction
    )


def test_bernstein_scaling_is_frozen_on_the_training_columns(
    experiment_record, tmp_path, monkeypatch
):
    from sysidentpy.utils.information_matrix import build_lagged_matrix

    record = experiment_record
    experiment = SystemIdentification(
        degree=2, out_lag=1, inp_lag=1, num_info_values=5, basis="bernstein", ext_lsq=False
    )
    first = experiment._fit_record(record)
    changed = record.command.copy()
    changed[record.split :] *= 100
    second = experiment._fit_record(replace(record, command=changed))
    np.testing.assert_allclose(first.model.theta, second.model.theta)
    x_train, x_valid, y_train, y_valid = record.partitions()
    lagged = build_lagged_matrix(x_train, y_train, [1], [1], "NARMAX")
    expected = lagged.copy()
    for i, data in enumerate((y_train, x_train), 1):
        expected[:, i] = np.clip((expected[:, i] - data.min()) / np.ptp(data), 0, 1)
    raw = basis_function.Bernstein(degree=2)
    np.testing.assert_allclose(
        first.model.basis_function.fit(lagged, 1, [1], [1]), raw.fit(expected, 1, [1], [1])
    )
    destination = tmp_path / "bernstein.syspy"
    _save_fitted_model(first.model, destination)
    np.testing.assert_allclose(
        load_model(file_name=str(destination)).predict(X=x_valid, y=y_valid), first.prediction
    )

    shown = {}
    monkeypatch.setattr(
        system_identification, "plot_combined_results_with_metrics", lambda **kw: shown.update(kw)
    )
    experiment._show_identification(record, first)
    labels = [row[0] for row in shown["model_panel"]["err_rows"][1:] if "Bernstein" in row[0]]
    assert labels
    for label in labels:
        series = x_train if "x1" in label else y_train
        assert "clip(" in label
        assert f"− {series.min():.8g}) / {np.ptp(series):.8g}, 0, 1)" in label


@pytest.mark.parametrize("basis", ["fourier", "bernstein"])
def test_equations_refuse_to_label_out_of_range_regressors(experiment_record, basis):
    experiment = SystemIdentification(
        degree=2, out_lag=1, inp_lag=1, num_info_values=4, basis=basis, ext_lsq=False
    )
    model = experiment._fit_record(experiment_record).model
    render = experiment._fourier_results if basis == "fourier" else experiment._univariate_results
    model.pivv[0] = len(model.regressor_code)
    with pytest.raises(ValueError, match="inconsistent .* regressor map"):
        render(model, [["x1(k-1)", "1", "0"]] * model.n_terms)
