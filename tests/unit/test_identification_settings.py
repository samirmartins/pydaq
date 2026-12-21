import numpy as np
import pytest
from sysidentpy.parameter_estimation import LeastSquares

from pydaq.get_model import ESTIMATORS, GetModel
from pydaq.utils.identification import IdentificationRecord


@pytest.fixture
def identification_record():
    rng = np.random.default_rng(42)
    command = rng.uniform(-0.4, 0.4, 320)
    response = np.zeros(command.size)
    for k in range(1, command.size):
        response[k] = 0.3 * response[k - 1] + 0.4 * command[k - 1] + 0.001 * np.sin(k)
    return IdentificationRecord(command, response, np.arange(command.size) * .04,
                                0, 240, command.size, (.04, "simulation"), None)


def test_named_estimator_uses_the_requested_parameters(identification_record, monkeypatch):
    ridge = ESTIMATORS["RidgeRegression"]
    unbiased_estimator = ridge.unbiased_estimator
    iterations = []

    def extended(estimator, *args, **kwargs):
        iterations.append(estimator.uiter)
        return unbiased_estimator(estimator, *args, **kwargs)

    monkeypatch.setattr(ridge, "unbiased_estimator", extended)
    experiment = GetModel(estimator="RidgeRegression", estimator_options={"alpha": .03, "uiter": 3})
    for _ in range(2):
        fit = experiment._fit_record(identification_record)
        assert fit.model.estimator.alpha == .03
        assert fit.model.estimator.unbiased and fit.model.estimator.uiter == 3
        assert np.isfinite(fit.rrse)
    assert iterations == [3, 3]


@pytest.mark.parametrize("params", [{"missing": 1}, {"alpha": -1}, {"alpha": np.inf}, {"uiter": 1.5}])
def test_named_estimator_reports_invalid_options(identification_record, params):
    experiment = GetModel(estimator="RidgeRegression", estimator_options=params)
    with pytest.raises(ValueError, match="RidgeRegression"):
        experiment._fit_record(identification_record)


def test_unsupported_els_cannot_silently_change_an_estimator(identification_record, monkeypatch):
    class FixedLeastSquares(LeastSquares):
        def __init__(self):
            super().__init__()

    monkeypatch.setitem(ESTIMATORS, "FixedLeastSquares", FixedLeastSquares)
    ordinary = GetModel(estimator="FixedLeastSquares", ext_lsq=False)._fit_record(identification_record)
    assert type(ordinary.model.estimator) is FixedLeastSquares

    requested = GetModel(estimator="FixedLeastSquares", ext_lsq=True)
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
                GetModel(estimator=name, ext_lsq=unbiased)._fit_record(identification_record)
            return
    fit = GetModel(degree=1, estimator=name, ext_lsq=unbiased)._fit_record(identification_record)
    assert type(fit.model.estimator) is ESTIMATORS[name]
    assert np.isfinite(fit.rrse)


@pytest.mark.parametrize("criterion", ["aic", "aicc", "bic"])
def test_frols_uses_the_chosen_information_criterion(identification_record, criterion):
    fit = GetModel(degree=1, ext_lsq=False, information_criterion=criterion)._fit_record(identification_record)
    assert fit.model.info_criteria == criterion
    assert np.all(np.isfinite(fit.model.info_values))
    assert fit.rrse < .05


def test_aicc_explains_when_the_candidate_models_exhaust_the_samples(identification_record):
    from dataclasses import replace

    short = replace(identification_record, split=8)
    with pytest.raises(ValueError, match="AICc.*training samples.*term limit"):
        GetModel(ext_lsq=False, information_criterion="aicc")._fit_record(short)


def test_unknown_information_criterion_is_rejected_before_acquisition(nidaq):
    with pytest.raises(ValueError, match="information criterion"):
        GetModel(information_criterion="unknown").get_model_nidaq()
    assert not nidaq.tasks


@pytest.mark.parametrize("group_size", [1, 2])
def test_aols_fits_and_exports_without_claiming_an_err_value(
        identification_record, group_size, monkeypatch, tmp_path):
    from sysidentpy.model_structure_selection import AOLS
    from sysidentpy.utils.save_load import load_model
    from pydaq import get_model

    experiment = GetModel(degree=1, out_lag=1, inp_lag=1, ext_lsq=False, selection_method="aols",
                          aols_terms=2, aols_group_size=group_size, aols_threshold=1e-7)
    fit = experiment._fit_record(identification_record)
    assert isinstance(fit.model, AOLS)
    assert (fit.model.k, fit.model.L, fit.model.threshold) == (2, group_size, 1e-7)
    assert fit.model.n_terms == 2 and fit.rrse < .05
    plotted = {}
    monkeypatch.setattr(get_model, "plot_combined_results_with_metrics", lambda **data: plotted.update(data))
    experiment._show_identification(identification_record, fit)
    panel = plotted["model_panel"]
    assert [row[2] for row in panel["err_rows"][1:]] == ["Unavailable"] * 2
    filename = tmp_path / "aols.syspy"
    panel["save_model"](filename)
    saved = load_model(file_name=str(filename))
    _, x_valid, _, y_valid = identification_record.partitions()
    np.testing.assert_allclose(saved.predict(X=x_valid, y=y_valid), fit.prediction)


@pytest.mark.parametrize("options, message", [
    ({"ext_lsq": True}, "AOLS.*extended least squares"),
    ({"aols_terms": 0}, "AOLS.*term"),
    ({"aols_group_size": 0}, "AOLS.*group"),
    ({"aols_threshold": np.nan}, "AOLS.*threshold"),
])
def test_aols_invalid_configuration_never_opens_the_device(nidaq, options, message):
    settings = {"ext_lsq": False, **options}
    with pytest.raises(ValueError, match=message):
        GetModel(selection_method="aols", **settings).get_model_nidaq()
    assert not nidaq.tasks
