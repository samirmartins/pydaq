from types import SimpleNamespace

import numpy as np
import pytest
from scipy.signal import lfilter

from pydaq.get_model import GetModel, display_formated_results, plot_combined_results_with_metrics
from pydaq.utils.signals import Signal


def test_identify_recovers_known_arx(tmp_path):
    u = np.array(Signal(6, 101).prbs_final(cycles=200, ao_max=5), float)
    y = lfilter([0, 0.3], [1, -0.5], u)
    model = GetModel(ts=0.1, degree=1, out_lag=2, inp_lag=2, num_info_values=4, start_save_time=0)
    model._identify(list(u), list(y))
    theta = dict(zip((int(c[0]) for c in model.final_model), model.theta.ravel()))
    assert theta[1001] == pytest.approx(0.5, rel=0.01) and theta[2001] == pytest.approx(0.3, rel=0.01)


def test_identify_handles_zero_residual_cross_correlation(monkeypatch):
    """Exact noiseless fits with identically zero residuals must not crash with ZeroDivisionError."""
    from pydaq import get_model as gm_mod

    u = np.array(Signal(6, 101).prbs_final(cycles=200, ao_max=5), float)
    y = lfilter([0, 0.3], [1, -0.5], u)
    monkeypatch.setattr(
        gm_mod,
        "compute_cross_correlation",
        lambda *a, **k: (_ for _ in ()).throw(ZeroDivisionError("float division by zero")),
    )
    model = GetModel(ts=0.1, degree=1, out_lag=2, inp_lag=2, num_info_values=4, start_save_time=0)
    model._identify(list(u), list(y))
    assert model.final_model is not None


def test_display_aligns_decimal_points(capsys):
    display_formated_results([["a", "1.5", "7"], ["b", "10.25", "100"]])
    first, second = capsys.readouterr().out.splitlines()
    assert first.index(".") == second.index(".") and len(first) == len(second)


@pytest.mark.parametrize("empty, message", [("y", "at least 1"), ("residuals", "Residuals")])
def test_results_plot_rejects_empty_arrays(empty, message):
    data = dict(y=[1], yhat=[1], residuals=[1], cross_corr=[1])
    data[empty] = []
    with pytest.raises(ValueError, match=message):
        plot_combined_results_with_metrics(**data, metrics_namelist=[], metrics_vallist=[])


def shown_texts(regressors, params, degree=1):
    model = GetModel()
    model.acquired_model = SimpleNamespace(
        basis_function=SimpleNamespace(degree=degree),
        final_model=np.array([code for code, _ in regressors]),
        theta=np.array(params).reshape(-1, 1),
        n_terms=len(params),
    )
    rows = [[name, f"{value}", "0"] for (_, name), value in zip(regressors, params)]
    win = model.show_results([["Regressors", "Parameters", "ERR"], *rows])
    return list(win.equation_texts)


def test_model_equation_and_transfer_function():
    regressors = [([1001], "y(k-1)"), ([2001], "x1(k-1)"), ([2002], "x1(k-2)")]
    texts = shown_texts(regressors, [0.5, 0.3, 0.1])
    # Two terms per line; the trailing "+" continues on the next one.
    assert "$y_k = 0.5000 y_{k-1}+0.3000 x_{k-1}+$" in texts
    assert "$0.1000 x_{k-2}$" in texts
    latex = texts[-1]
    assert r"0.3000\,z^{-1}\,+\,0.1000\,z^{-2}" in latex and r"1\,-\,0.5000\,z^{-1}" in latex


def test_model_without_input_terms_and_negative_parameter():
    latex = shown_texts([([1001], "y(k-1)")], [-0.5])[-1]
    assert r"\frac{1}{1\,+\,0.5000\,z^{-1}}" in latex


def test_nonlinear_model_shows_only_the_equation():
    texts = shown_texts([([0], "1"), ([1001], "y(k-1)")], [2.0, 0.5], degree=2)
    assert any(t.startswith("$y_k = 2.0000+0.5000 y_{k-1}") for t in texts)
    assert not any("H[z]" in t for t in texts)


def test_incomplete_recording_is_flagged():
    model = GetModel()
    model.cycles = 10
    assert "5 of 10 samples" in model._recording_warning(5)
    # Arduino pairs inputs from the second frame, so nine samples are a complete session
    assert model._recording_warning(9) is None and model._recording_warning(10) is None


def test_transfer_function_draws_its_fraction_bars():
    from PySide6 import QtGui, QtWidgets

    model = GetModel()
    model.acquired_model = SimpleNamespace(
        basis_function=SimpleNamespace(degree=1),
        final_model=np.array([[1001], [2001]]),
        theta=np.array([0.5, 0.3]).reshape(-1, 1),
        n_terms=2,
    )
    win = model.show_results([["Regressors", "Parameters", "ERR"], ["y(k-1)", "0.5", "0"], ["x1(k-1)", "0.3", "0"]])
    label = next(lbl for lbl in win.findChildren(QtWidgets.QLabel) if "H</i>[" in lbl.text())
    win.show()
    QtWidgets.QApplication.processEvents()
    image = label.grab().toImage()
    ink = QtGui.QColor("#16325F")

    def bar_rows():
        # A fraction bar is a horizontal run of text colour far longer than any glyph
        for y in range(image.height()):
            run = 0
            for x in range(image.width()):
                c = image.pixelColor(x, y)
                close = max(abs(c.red() - ink.red()), abs(c.green() - ink.green()), abs(c.blue() - ink.blue())) < 40
                run = run + 1 if close else 0
                if run >= 30:
                    yield y
                    break

    # Y[z]/X[z] and the numerator over the denominator share one row of bars
    assert list(bar_rows())


def test_diverging_model_is_flagged(monkeypatch):
    """A model whose free run diverges must say so instead of showing NaN metrics silently."""
    from sysidentpy.model_structure_selection import FROLS

    u = np.array(Signal(6, 101).prbs_final(cycles=200, ao_max=5), float)
    y = lfilter([0, 0.3], [1, -0.5], u)
    monkeypatch.setattr(FROLS, "predict", lambda self, X, y: np.full((len(y), 1), np.inf))
    model = GetModel(ts=0.1, degree=1, out_lag=2, inp_lag=2, num_info_values=4, start_save_time=0)
    model._identify(list(u), list(y))
    assert "diverges" in model.results_window.warning.text()
    assert not model.results_window.warning.isHidden()
