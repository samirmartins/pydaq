import numpy as np
import pytest
from sysidentpy.parameter_estimation import LeastSquares

from pydaq.system_identification import ESTIMATORS, SystemIdentification
from pydaq.utils.identification import IdentificationRecord


@pytest.fixture
def identification_record():
    rng = np.random.default_rng(42)
    command = rng.uniform(-0.4, 0.4, 320)
    response = np.zeros(command.size)
    for k in range(1, command.size):
        response[k] = 0.3 * response[k - 1] + 0.4 * command[k - 1] + 0.001 * np.sin(k)
    return IdentificationRecord(
        command,
        response,
        np.arange(command.size) * 0.04,
        0,
        240,
        command.size,
        (0.04, "simulation"),
        None,
    )


def test_impossible_polynomial_matrix_is_rejected_before_calling_sysidentpy(
    identification_record, monkeypatch
):
    from pydaq import system_identification

    def unexpected_fit(*args, **kwargs):
        pytest.fail("Attempted to allocate the infeasible design matrix")

    monkeypatch.setattr(system_identification, "FROLS", unexpected_fit)
    monkeypatch.setattr(system_identification, "physical_memory_bytes", lambda: 4 * 1024**3)
    model = SystemIdentification(degree=8, inp_lag=50, out_lag=50, ext_lsq=False)
    with pytest.raises(ValueError, match="memory"):
        model._fit_record(identification_record)


def test_named_estimator_uses_the_requested_parameters(identification_record, monkeypatch):
    ridge = ESTIMATORS["RidgeRegression"]
    unbiased_estimator = ridge.unbiased_estimator
    iterations = []

    def extended(estimator, *args, **kwargs):
        iterations.append(estimator.uiter)
        return unbiased_estimator(estimator, *args, **kwargs)

    monkeypatch.setattr(ridge, "unbiased_estimator", extended)
    experiment = SystemIdentification(
        estimator="RidgeRegression", estimator_options={"alpha": 0.03, "uiter": 3}
    )
    for _ in range(2):
        fit = experiment._fit_record(identification_record)
        assert fit.model.estimator.alpha == 0.03
        assert fit.model.estimator.unbiased and fit.model.estimator.uiter == 3
        assert np.isfinite(fit.rrse)
    assert iterations == [3, 3]


@pytest.mark.parametrize(
    "params", [{"missing": 1}, {"alpha": -1}, {"alpha": np.inf}, {"uiter": 1.5}]
)
def test_named_estimator_reports_invalid_options(identification_record, params):
    experiment = SystemIdentification(estimator="RidgeRegression", estimator_options=params)
    with pytest.raises(ValueError, match="RidgeRegression"):
        experiment._fit_record(identification_record)


def test_unsupported_els_cannot_silently_change_an_estimator(identification_record, monkeypatch):
    class FixedLeastSquares(LeastSquares):
        def __init__(self):
            super().__init__()

    monkeypatch.setitem(ESTIMATORS, "FixedLeastSquares", FixedLeastSquares)
    ordinary = SystemIdentification(estimator="FixedLeastSquares", ext_lsq=False)._fit_record(
        identification_record
    )
    assert type(ordinary.model.estimator) is FixedLeastSquares

    requested = SystemIdentification(estimator="FixedLeastSquares", ext_lsq=True)
    with pytest.raises(ValueError, match="FixedLeastSquares.*extended least squares"):
        requested._fit_record(identification_record)


@pytest.mark.parametrize("name", list(ESTIMATORS))
@pytest.mark.parametrize("unbiased", [False, True])
def test_listed_estimator_fits_with_its_defaults(identification_record, name, unbiased):
    if name == "NonNegativeLeastSquares":
        try:
            ESTIMATORS[name]().optimize(np.ones((1, 1)), np.ones((1, 1)))
        except TypeError as error:
            assert "atol" in str(error)
            with pytest.raises(ValueError, match="NonNegativeLeastSquares.*SciPy.*atol"):
                SystemIdentification(estimator=name, ext_lsq=unbiased)._fit_record(
                    identification_record
                )
            return
    fit = SystemIdentification(degree=1, estimator=name, ext_lsq=unbiased)._fit_record(
        identification_record
    )
    assert type(fit.model.estimator) is ESTIMATORS[name]
    assert np.isfinite(fit.rrse)


@pytest.mark.parametrize("criterion", ["aic", "aicc", "bic", "fpe", "lilc", "apress"])
def test_frols_uses_the_chosen_information_criterion(identification_record, criterion):
    from sysidentpy.basis_function import Polynomial
    from sysidentpy.model_structure_selection import FROLS

    params = {"apress_lambda": 2.5} if criterion == "apress" else {}
    x_train, x_valid, y_train, y_valid = identification_record.partitions()
    direct = FROLS(
        ylag=[1, 2],
        xlag=[1, 2],
        n_info_values=6,
        info_criteria=criterion,
        basis_function=Polynomial(degree=1),
        estimator=LeastSquares(),
        **params,
    )
    direct.fit(X=x_train, y=y_train)
    fit = SystemIdentification(
        degree=1, ext_lsq=False, information_criterion=criterion, **params
    )._fit_record(identification_record)
    assert fit.model.info_criteria == criterion
    np.testing.assert_allclose(fit.model.info_values, direct.info_values)
    np.testing.assert_allclose(fit.prediction, direct.predict(X=x_valid, y=y_valid))
    assert fit.rrse < 0.05


@pytest.mark.parametrize(
    "criterion, params, split, message",
    [
        ("apress", {"apress_lambda": 0}, 24, "lambda"),
        ("apress", {"apress_lambda": np.nan}, 24, "lambda"),
        ("apress", {"apress_lambda": 5}, 12, "APRESS.*training samples"),
        ("fpe", {}, 7, "FPE.*training samples"),
        ("lilc", {}, 3, "LILC.*training samples"),
    ],
)
def test_information_criteria_validate_the_usable_samples(
    identification_record, criterion, params, split, message
):
    from dataclasses import replace

    with pytest.raises(ValueError, match=message):
        SystemIdentification(ext_lsq=False, information_criterion=criterion, **params)._fit_record(
            replace(identification_record, split=split)
        )


def test_aicc_explains_when_the_candidate_models_exhaust_the_samples(identification_record):
    from dataclasses import replace

    short = replace(identification_record, split=8)
    with pytest.raises(ValueError, match="AICc.*training samples.*term limit"):
        SystemIdentification(ext_lsq=False, information_criterion="aicc")._fit_record(short)


def test_unknown_information_criterion_is_rejected_before_acquisition(nidaq):
    with pytest.raises(ValueError, match="information criterion"):
        SystemIdentification(information_criterion="unknown").system_identification_nidaq()
    assert not nidaq.tasks


@pytest.mark.parametrize("group_size", [1, 2])
def test_aols_fits_and_exports_without_claiming_an_err_value(
    identification_record, group_size, monkeypatch, tmp_path
):
    from sysidentpy.model_structure_selection import AOLS
    from sysidentpy.utils.save_load import load_model

    from pydaq import system_identification

    experiment = SystemIdentification(
        degree=1,
        out_lag=1,
        inp_lag=1,
        ext_lsq=False,
        selection_method="aols",
        aols_terms=2,
        aols_group_size=group_size,
        aols_threshold=1e-7,
    )
    fit = experiment._fit_record(identification_record)
    assert isinstance(fit.model, AOLS)
    assert (fit.model.k, fit.model.L, fit.model.threshold) == (2, group_size, 1e-7)
    assert fit.model.n_terms == 2 and fit.rrse < 0.05
    plotted = {}
    monkeypatch.setattr(
        system_identification,
        "plot_combined_results_with_metrics",
        lambda **data: plotted.update(data),
    )
    experiment._show_identification(identification_record, fit)
    panel = plotted["model_panel"]
    assert [row[2] for row in panel["err_rows"][1:]] == ["Unavailable"] * 2
    filename = tmp_path / "aols.syspy"
    panel["save_model"](filename)
    saved = load_model(file_name=str(filename))
    _, x_valid, _, y_valid = identification_record.partitions()
    np.testing.assert_allclose(saved.predict(X=x_valid, y=y_valid), fit.prediction)


@pytest.mark.parametrize(
    "options, message",
    [
        ({"ext_lsq": True}, "AOLS.*extended least squares"),
        ({"aols_terms": 0}, "AOLS.*term"),
        ({"aols_group_size": 0}, "AOLS.*group"),
        ({"aols_threshold": np.nan}, "AOLS.*threshold"),
    ],
)
def test_aols_invalid_configuration_never_opens_the_device(nidaq, options, message):
    settings = {"ext_lsq": False, **options}
    with pytest.raises(ValueError, match=message):
        SystemIdentification(selection_method="aols", **settings).system_identification_nidaq()
    assert not nidaq.tasks


@pytest.mark.parametrize("method", ["frols", "aols"])
@pytest.mark.parametrize("ensemble", [False, True])
def test_fourier_displays_the_actual_selected_harmonics(method, ensemble, tmp_path, monkeypatch):
    from sysidentpy.basis_function import Fourier
    from sysidentpy.utils.save_load import load_model

    from pydaq import system_identification

    rng = np.random.default_rng(19)
    command = rng.uniform(-1.55, 1.55, 480)
    response = np.zeros_like(command)
    period = 3.2
    angular = 2 * np.pi / period
    for k in range(1, command.size):
        feedback = 0.3 * response[k - 1] if ensemble else 0.18 * np.sin(angular * response[k - 1])
        response[k] = (
            feedback
            + 0.55 * np.sin(angular * command[k - 1])
            - 0.15 * np.cos(2 * angular * command[k - 1])
            + 0.001 * np.sin(3.4 * k)
        )
    record = IdentificationRecord(
        command,
        response,
        np.arange(command.size) * 0.04,
        0,
        350,
        command.size,
        (0.04, "simulation"),
        None,
    )
    experiment = SystemIdentification(
        degree=1,
        out_lag=1,
        inp_lag=1,
        ext_lsq=False,
        num_info_values=3,
        selection_method=method,
        basis="fourier",
        fourier_harmonics=2,
        fourier_period=period,
        fourier_ensemble=ensemble,
    )
    fit = experiment._fit_record(record)
    assert isinstance(fit.model.basis_function, Fourier)
    assert fit.rrse < 0.02

    plotted = {}
    monkeypatch.setattr(
        system_identification,
        "plot_combined_results_with_metrics",
        lambda **data: plotted.update(data),
    )
    experiment._show_identification(record, fit)
    panel = plotted["model_panel"]
    assert not panel["transfers"]
    terms = dict((row[0], float(row[1])) for row in panel["err_rows"][1:])
    feedback_term = "y(k-1)" if ensemble else f"sin(2π × 1 × y(k-1) / {period:g})"
    assert terms == pytest.approx(
        {
            f"cos(2π × 2 × x1(k-1) / {period:g})": -0.15,
            f"sin(2π × 1 × x1(k-1) / {period:g})": 0.55,
            feedback_term: 0.3 if ensemble else 0.18,
        },
        abs=0.005,
    )
    latex = " ".join(panel["equation_texts"])
    assert r"\cos" in latex and r"\sin" in latex
    filename = tmp_path / "fourier.syspy"
    panel["save_model"](filename)
    _, x_valid, _, y_valid = record.partitions()
    np.testing.assert_allclose(
        load_model(file_name=str(filename)).predict(X=x_valid, y=y_valid), fit.prediction
    )


@pytest.mark.parametrize(
    "options, message",
    [
        ({"fourier_harmonics": 0}, "Fourier.*harmonics"),
        ({"fourier_period": np.inf}, "Fourier.*period"),
    ],
)
def test_fourier_validates_its_parameters_before_collection(nidaq, options, message):
    with pytest.raises(ValueError, match=message):
        SystemIdentification(basis="fourier", **options).system_identification_nidaq()
    assert not nidaq.tasks


@pytest.mark.parametrize(
    "settings, size, reason",
    [
        (dict(selection_method="unknown"), 12, "available method"),
        (dict(basis="bilinear"), 12, "degree 2"),
        (dict(selection_method="aols", aols_terms=9), 12, "at most"),
        (dict(selection_method="er", method_options={"k": 12}), 12, "nearest-neighbor"),
        (
            dict(selection_method="rmss", method_options={"resampling": "loo"}),
            2000,
            "memory budget",
        ),
        (dict(selection_method="uofr"), 10, "test function"),
        (dict(selection_method="uofr", method_options={"sobolev_order": 4}), 20, "B-spline"),
        (dict(basis="fourier", fourier_ensemble="yes"), 10, "include polynomial"),
        (dict(selection_method="osf", basis="legendre"), 10, "FROLS or AOLS"),
        (dict(selection_method="aols", basis="bilinear"), 10, "Use FROLS"),
        (dict(basis="unknown"), 10, "available basis"),
        (dict(basis="polynomial", basis_options={"ensemble": True}), 10, "does not offer"),
        ({}, 1, "insufficient samples"),
    ],
)
def test_incompatible_models_are_rejected_before_fitting(settings, size, reason):
    obj = SystemIdentification(
        inp_lag=1, out_lag=1, degree=1, ext_lsq=False, num_info_values=2, **settings
    )
    x = np.arange(size)[:, None]
    with pytest.raises(ValueError, match=reason):
        obj._estimate_model(x, x)


def test_unsupported_estimator_parameters_do_not_reach_solver():
    from pydaq.utils.identification import aols_keywords, estimator_keywords

    with pytest.raises(ValueError, match="extended"):
        aols_keywords(1, 1, 0.1, True)
    for value in (0, 1.01):
        with pytest.raises(ValueError, match="lam must"):
            estimator_keywords(ESTIMATORS["RecursiveLeastSquares"], {"lam": value}, False)
    custom = SystemIdentification(estimator=LeastSquares(), estimator_options={"uiter": 1})
    with pytest.raises(ValueError, match="custom estimator"):
        custom._estimator_config()


def test_windows_memory_limit_is_in_bytes_or_unavailable(monkeypatch):
    import ctypes
    import os
    from types import SimpleNamespace

    from pydaq.utils.identification import physical_memory_bytes

    def memory(pointer):
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_ulonglong))[0] = 8192
        return True

    kernel = SimpleNamespace(GetPhysicallyInstalledSystemMemory=memory)
    with monkeypatch.context() as patch:
        patch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel), raising=False)
        patch.setattr(os, "name", "nt")
        total = physical_memory_bytes.__wrapped__()
        kernel.GetPhysicallyInstalledSystemMemory = lambda pointer: False
        unknown = physical_memory_bytes.__wrapped__()
    assert total == 8192 * 1024 and unknown is None


def test_bernstein_ensemble_keeps_lag_columns_in_physical_units():
    from pydaq.utils.bernstein import ScaledBernstein

    x = np.arange(10.0) + 2
    y = 3.0 * x
    with pytest.raises(ValueError, match="varying"):
        ScaledBernstein(2, command=x, response=np.ones_like(y))
    basis = ScaledBernstein(2, command=x, response=y, ensemble=True)
    features = basis.fit(np.column_stack((np.ones_like(x), y, x)))
    np.testing.assert_allclose(features[:, :2], np.column_stack((y[1:], x[1:])))


@pytest.mark.parametrize(
    "contents",
    [
        [[0.0, 0.0]],
        [[1.0, 0.0], [1.0, 2.0]],
        [[0.0, 1.0], [1.0, 1.0]],
        [[0.0, 1.0], [1.0, np.inf]],
        [[0.0, 1.0, 2.0], [1.0, 2.0, 3.0]],
    ],
)
def test_merr_rejects_invalid_static_columns_before_collecting(tmp_path, contents):
    source = tmp_path / "static.csv"
    np.savetxt(source, contents, delimiter=",")
    experiment = SystemIdentification(
        selection_method="merr", merr_static_curve=str(source), ext_lsq=False
    )
    with pytest.raises(ValueError, match="two finite, varying columns"):
        experiment._validate_identification_options()


def test_live_identification_cannot_run_an_offline_only_method(identification_record):
    with pytest.raises(ValueError, match="FROLS or AOLS"):
        SystemIdentification()._fit_live_record(identification_record, {"selection_method": "merr"})


@pytest.mark.parametrize("lag", [1, 3])
def test_validation_scores_only_forecast_samples(identification_record, lag):
    from dataclasses import replace

    record = replace(identification_record, end=249)
    experiment = SystemIdentification(degree=1, inp_lag=lag, out_lag=lag, ext_lsq=False)
    fit = experiment._fit_record(record)
    measured = record.response[240 + lag : 249]
    error = measured - fit.prediction[lag:].ravel()
    assert fit.rrse == pytest.approx(
        np.linalg.norm(error) / np.linalg.norm(measured - measured.mean())
    )
    with pytest.raises(ValueError, match="validation"):
        experiment._fit_record(replace(record, end=241 + lag))
