import json

import numpy as np
from PySide6.QtWidgets import QFileDialog

from pydaq.get_model import GetModel
from pydaq.guis.multiobjective_identification import ParetoAnalysisWindow, ParetoSetup
from pydaq.utils.identification import IdentificationRecord
from pydaq.utils.static_identification import StaticCurve


def test_inspect_ails_identifies_the_selected_merr_structure(qtbot, monkeypatch):
    from pydaq.utils.multiobjective_identification import fit_family, pareto_weights

    u = np.random.default_rng(23).uniform(.7, 3.8, 180)
    y = np.zeros_like(u)
    for k in range(1, len(y)):
        y[k] = .25 * y[k - 1] + .4 * u[k - 1] + .002 * np.sin(k)
    record = IdentificationRecord(u, y, np.arange(len(u)) * .04, 0, 108, 180, (.04, "simulation"), None)
    curve = StaticCurve.from_polynomial([0., .51, .013], .7, 3.8, 16)
    experiment = GetModel(degree=1, inp_lag=1, out_lag=1, num_info_values=3, information_criterion="bic")
    window = ParetoAnalysisWindow(experiment, record, ParetoSetup(curve, count=5), previously_seen=False)
    qtbot.addWidget(window)
    family, _ = fit_family(experiment, record, window.partitions.training, curve, "merr", pareto_weights(5))
    window.structure = next(entry.model for entry in family if entry.method == "merr")
    window.run.click()
    qtbot.waitUntil(lambda: window.result is not None, timeout=15_000)
    row = next(i for i, point in enumerate(window.result.points) if point.candidate.method == "ails")
    window.plot.select(row)
    labels = []
    monkeypatch.setattr(GetModel, "_show_identification", lambda self, record, fit: labels.append(self._fit_label(fit)))
    window.inspect.click()
    assert labels == ["AILS · Polynomial · MERR · BIC structure"]


def test_pareto_extremes_training_diagnostics_and_branch_stability(qtbot, monkeypatch, tmp_path):
    u = np.random.default_rng(14).uniform(1, 4, 120)
    y = np.r_[0., .4 * u[:-1] + .003 * np.sin(np.arange(len(u) - 1))]
    record = IdentificationRecord(u, y, np.arange(len(u)) * .04, 0, 90, len(u), (.04, "simulation"), None)
    experiment = GetModel(degree=1, inp_lag=1, out_lag=1, ext_lsq=True, num_info_values=3,
                          estimator="RidgeRegression", information_criterion="bic", basis="fourier")
    setup = ParetoSetup(StaticCurve.from_polynomial([0., .6], 1., 4., 12), count=5)
    window = ParetoAnalysisWindow(experiment, record, setup, previously_seen=False)
    qtbot.addWidget(window)
    window.show()
    window.run.click()
    qtbot.waitUntil(lambda: window.result is not None, timeout=15_000)

    plot = window.plot
    dynamic = min(window.result.front, key=lambda index: window.result.points[index].objectives[0])
    static = min(window.result.front, key=lambda index: window.result.points[index].objectives[1])
    assert dynamic != static
    plot.best_dynamic.click()
    assert plot.selected == dynamic
    plot.best_static.click()
    assert plot.selected == static
    assert "Training SSE" in plot.diagnostics.text()
    assert "Local stability" in plot.diagnostics.text()
    assert "12/12" in plot.diagnostics.text()
    assert "Best static" in plot.table.item(static, 0).text()
    assert "Best dynamic" in plot.table.item(dynamic, 0).text()

    report_file = tmp_path / "report.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(report_file), ""))
    window.report.click()
    report = json.loads(report_file.read_text(encoding="utf-8"))
    assert report["extremes"] == {"dynamic": dynamic, "static": static}
    assert len(report["models"][static]["equilibrium_stability"]) == len(setup.curve.samples)
    assert report["models"][static]["training_costs"]
    assert report["settings"]["estimator"] == "LeastSquares"
    assert report["settings"]["basis"] == "polynomial"
    assert report["settings"]["information_criterion"] == "aic"
    assert not report["settings"]["ext_lsq"]
    assert report["method"] == "ails"
