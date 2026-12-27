import json

import numpy as np
from PySide6.QtWidgets import QDialog, QFileDialog

from pydaq.guis.multiobjective_identification import ParetoAnalysisWindow, ParetoSetup
from pydaq.system_identification import SystemIdentification
from pydaq.utils.identification import IdentificationRecord
from pydaq.utils.static_identification import StaticCurve


def test_inspect_ails_identifies_the_selected_merr_structure(qtbot, monkeypatch):
    from pydaq.utils.multiobjective_identification import fit_family, pareto_weights

    u = np.random.default_rng(23).uniform(0.7, 3.8, 180)
    y = np.zeros_like(u)
    for k in range(1, len(y)):
        y[k] = 0.25 * y[k - 1] + 0.4 * u[k - 1] + 0.002 * np.sin(k)
    record = IdentificationRecord(
        u, y, np.arange(len(u)) * 0.04, 0, 108, 180, (0.04, "simulation"), None
    )
    curve = StaticCurve.from_polynomial([0.0, 0.51, 0.013], 0.7, 3.8, 16)
    experiment = SystemIdentification(
        degree=1, inp_lag=1, out_lag=1, num_info_values=3, information_criterion="bic"
    )
    window = ParetoAnalysisWindow(
        experiment, record, ParetoSetup(curve, count=5), previously_seen=False
    )
    qtbot.addWidget(window)
    family, _ = fit_family(
        experiment, record, window.partitions.training, curve, "merr", pareto_weights(5)
    )
    window.structure = next(entry.model for entry in family if entry.method == "merr")
    window.run.click()
    qtbot.waitUntil(lambda: window.result is not None, timeout=15_000)
    row = next(
        i for i, point in enumerate(window.result.points) if point.candidate.method == "ails"
    )
    window.plot.select(row)
    labels = []
    with monkeypatch.context() as patch:
        patch.setattr(
            SystemIdentification,
            "_show_identification",
            lambda self, record, fit: labels.append(self._fit_label(fit)),
        )
        window.inspect.click()
    assert labels == ["AILS · Polynomial · MERR · BIC structure"]
    panels = []
    monkeypatch.setattr(
        "pydaq.system_identification.plot_combined_results_with_metrics",
        lambda **kwargs: panels.append(kwargs["model_panel"]),
    )
    window.inspect.click()
    assert panels[0]["err_rows"][0][-1] == "ERR (MERR structure)"


def test_pareto_extremes_training_diagnostics_and_branch_stability(qtbot, monkeypatch, tmp_path):
    u = np.random.default_rng(14).uniform(1, 4, 120)
    y = np.r_[0.0, 0.4 * u[:-1] + 0.003 * np.sin(np.arange(len(u) - 1))]
    record = IdentificationRecord(
        u, y, np.arange(len(u)) * 0.04, 0, 90, len(u), (0.04, "simulation"), None
    )
    experiment = SystemIdentification(
        degree=1,
        inp_lag=1,
        out_lag=1,
        ext_lsq=True,
        num_info_values=3,
        estimator="RidgeRegression",
        information_criterion="bic",
        basis="fourier",
    )
    measured = StaticCurve(
        [[1.0, 0.5], [2.0, 1.1], [3.0, 1.7], [4.0, 2.3]], "Imported", "bench.dat"
    )
    setup = ParetoSetup(
        StaticCurve.from_polynomial([0.0, 0.6], 1.0, 4.0, 12), count=5, experimental_curve=measured
    )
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
    window.report.trigger()
    report = json.loads(report_file.read_text(encoding="utf-8"))
    assert report["extremes"] == {"dynamic": dynamic, "static": static}
    assert len(report["models"][static]["equilibrium_stability"]) == len(setup.curve.samples)
    assert report["models"][static]["training_costs"]
    assert report["settings"]["estimator"] == "LeastSquares"
    assert report["settings"]["basis"] == "polynomial"
    assert report["settings"]["information_criterion"] == "aic"
    assert not report["settings"]["ext_lsq"]
    assert report["method"] == "ails"
    comparison = report["theory_check"]
    assert comparison["source"] == "bench.dat" and comparison["points"] == measured.samples.tolist()
    np.testing.assert_allclose([comparison["bias"], comparison["rmse"]], [0.1, 0.1])

    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: ("", ""))
    previous = window.status.text()
    window.report.trigger()
    window.save.trigger()
    assert window.status.text() == previous
    destination = tmp_path / "missing" / "family"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(destination), ""))
    window.report.trigger()
    assert "family.json" in window.status.text()
    window.status.clear()
    window.save.trigger()
    assert "missing" in window.status.text()
    assert not destination.parent.exists()


def test_reopen_pareto_sources_and_validate_gain_and_hold(qtbot, tmp_path, monkeypatch):
    from pydaq.guis.multiobjective_identification import ParetoConfigDialog
    from pydaq.utils.static_identification import StaticSweepSettings

    sweep = StaticSweepSettings(1.0, 4.0, 8, 0.5, 2.0, 0.01, True, "descending")
    dialog = ParetoConfigDialog(ParetoSetup(sweep=sweep, method="merr"))
    qtbot.addWidget(dialog)
    assert dialog.settings().sweep == sweep
    dialog.minimum_hold.setValue(3)
    dialog.accept()
    assert not dialog.result() and "maximum hold" in dialog.note.text()

    path = tmp_path / "curve.dat"
    levels = np.linspace(1.0, 4.0, 12)
    np.savetxt(path, np.column_stack((levels, 0.6 * levels)))
    setup = ParetoSetup(
        StaticCurve.from_polynomial([0.0, 0.6], 1.0, 4.0, 12),
        experimental_curve=StaticCurve.from_file(str(path)),
    )
    dialog = ParetoConfigDialog(setup, excitation_range=(1.5, 3.0))
    qtbot.addWidget(dialog)
    assert "covers" in dialog.coverage.text()
    assert dialog.settings().theory_agreement.rmse < 1e-10
    dialog._clear_experiment()
    assert dialog.settings().experimental_curve is None
    dialog.source.setCurrentIndex(dialog.source.findData("imported"))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(path), ""))
    dialog._browse(dialog.file)
    dialog.gain.setChecked(True)
    dialog.accept()
    assert "third column" in dialog.note.text() and not dialog.result()
    dialog.gain.setChecked(False)
    dialog.accept()
    np.testing.assert_allclose(dialog.selected_setup.curve.samples[:, 0], levels)


def test_pareto_retains_tested_model_when_selection_changes(qtbot, tmp_path, monkeypatch):
    from sysidentpy.utils.save_load import load_model

    from pydaq.guis.multiobjective_identification import ParetoConfigDialog

    u = np.random.default_rng(14).uniform(1, 4, 120)
    y = np.r_[0.0, 0.4 * u[:-1] + 0.003 * np.sin(np.arange(len(u) - 1))]
    record = IdentificationRecord(
        u, y, np.arange(len(u)) * 0.04, 0, 90, len(u), (0.04, "simulation"), None
    )
    experiment = SystemIdentification(degree=1, inp_lag=1, out_lag=1, num_info_values=3)
    curve = StaticCurve.from_polynomial([0.0, 0.6], 1.0, 4.0, 12)
    experiment.pareto_setup = ParetoSetup(curve, count=6, gain=True)
    experiment._offline_source = lambda: record

    def configure(dialog):
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(ParetoConfigDialog, "exec", configure)
    saved = tmp_path / "selected.syspy"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(saved), ""))

    def analyze(window):
        qtbot.addWidget(window)
        window.train.setValue(95)
        assert not window.run.isEnabled()
        window.train.setValue(60)
        window.run.click()
        qtbot.waitUntil(lambda: window.result is not None, timeout=15000)
        assert window.plot.table.horizontalHeaderItem(5).text() == "Gain MAE"
        window.plot.select(0)
        window.save.trigger()
        window.test_button.click()
        qtbot.waitUntil(lambda: not window.timer.isActive(), timeout=15000)
        window.plot.select(1)
        window.close_button.click()
        assert window.selected_model is window.result.points[0].candidate.model
        return QDialog.result(window)

    monkeypatch.setattr(ParetoAnalysisWindow, "exec", analyze)
    experiment._open_pareto(None, {}, False)
    loaded = load_model(file_name=str(saved))
    np.testing.assert_array_equal(loaded.theta, experiment.theta)
    np.testing.assert_array_equal(loaded.final_model, experiment.final_model)


def test_cancelled_refinement_keeps_the_previous_front(qtbot, monkeypatch):
    from concurrent.futures import Future
    from types import SimpleNamespace

    record = IdentificationRecord(
        np.arange(100), np.arange(100), np.arange(100), 0, 60, 100, (1.0, ""), None
    )
    setup = ParetoSetup(StaticCurve.from_polynomial([0.0, 1.0], 0.0, 100.0, 12), method="merr")
    window = ParetoAnalysisWindow(SystemIdentification(), record, setup, previously_seen=False)
    qtbot.addWidget(window)
    point = SimpleNamespace(candidate=SimpleNamespace(model=object()))
    previous = window.result = SimpleNamespace(points=[point])
    window.plot.selected = 0

    def pending(kind, function):
        window.work_type = kind
        window.future = Future()

    monkeypatch.setattr(window, "_work", pending)
    window._refine()
    assert window.structure is point.candidate.model and window._fitting_setup.method == "ails"
    window.reject()
    assert window.cancelled.is_set()
    window.future.set_result(None)
    window._collect()
    assert window.result is previous and "Cancelled" in window.status.text()
    assert window.close_button.isEnabled()
    window.cancelled.clear()
    pending("family", None)
    window.future.set_exception(ValueError("Unstable equilibrium"))
    window._collect()
    assert window.status.text() == "Unstable equilibrium"
    assert window.result is previous
