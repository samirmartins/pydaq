import numpy as np
import pytest

from pydaq.system_identification import SystemIdentification
from pydaq.utils.identification import IdentificationRecord


@pytest.fixture
def recording():
    u = np.random.default_rng(7).uniform(-0.4, 0.4, 120)
    y = np.r_[0, 0.6 * u[:-1]]
    return IdentificationRecord(
        u, y, np.arange(len(u)) * 0.04, 0, 90, len(u), (0.04, "simulation"), None
    )


def test_workbench_can_plan_offline_search_before_collecting(qtbot):
    from pydaq.guis.gui_helpers import apply_identification_prbs
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    desk.buttons.button(3).click()
    form = desk.form
    form.offline_selection.setChecked(True)
    experiment = SystemIdentification()
    apply_identification_prbs(form, experiment)
    assert experiment.offline_search


def test_offline_dialog_runs_one_search_and_flags_reopening(qtbot, recording):
    from pydaq.guis.offline_identification import OfflineIdentificationWindow

    experiment = SystemIdentification(degree=1, inp_lag=1, out_lag=1, ext_lsq=False)
    window = OfflineIdentificationWindow(experiment, recording, {}, previously_seen=False)
    qtbot.addWidget(window)
    window.show()
    assert "72 training / 24 validation / 24 test" in window.preview.text()
    window.start.click()
    qtbot.waitUntil(lambda: window.result_data is not None, timeout=10000)
    assert "Reserved test RRSE" in window.test_label.text()
    assert window.ranking.rowCount() > 0
    experiment._offline_seen = True
    reopened = OfflineIdentificationWindow(experiment, recording, {}, previously_seen=False)
    qtbot.addWidget(reopened)
    assert "Exploratory" in reopened.independence.text()


def test_unreadable_merr_curve_only_rejects_merr_candidates(qtbot, recording, tmp_path):
    from pydaq.guis.offline_identification import OfflineIdentificationWindow

    experiment = SystemIdentification(
        degree=1,
        inp_lag=1,
        out_lag=1,
        ext_lsq=False,
        selection_method="merr",
        merr_static_curve=str(tmp_path / "missing.csv"),
    )
    window = OfflineIdentificationWindow(
        experiment, recording, experiment._comparison_settings(None), previously_seen=False
    )
    qtbot.addWidget(window)
    window.start.click()
    qtbot.waitUntil(lambda: not window.timer.isActive(), timeout=10000)
    result = window.result_data
    assert result is not None
    assert result.ranked[0].settings["selection_method"] == "frols"
    assert len(result.rejected) == 1
    assert "MERR static curve" in result.rejected[0][1]


def test_offline_dialog_rejects_two_prbs_periods_without_fitting(qtbot, recording):
    from dataclasses import replace

    from pydaq.guis.offline_identification import OfflineIdentificationWindow

    window = OfflineIdentificationWindow(
        SystemIdentification(), replace(recording, block_samples=60), {}, previously_seen=False
    )
    qtbot.addWidget(window)
    assert not window.start.isEnabled()
    assert "2 complete excitation blocks" in window.preview.text()


def test_inspect_save_and_export_use_same_winner_and_reserved_interval(
    recording, qtbot, monkeypatch, tmp_path
):
    import json
    from dataclasses import replace

    from PySide6 import QtWidgets as W
    from sysidentpy.utils.save_load import load_model

    from pydaq.guis.offline_identification import OfflineIdentificationWindow

    experiment = SystemIdentification(degree=1, inp_lag=1, out_lag=1, ext_lsq=False)
    inspected = []
    monkeypatch.setattr(
        SystemIdentification,
        "_show_identification",
        lambda self, rec, fit: inspected.append((rec, fit)),
    )
    target = tmp_path / "winner"
    monkeypatch.setattr(W.QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))

    def search(window):
        window.start.click()
        qtbot.waitUntil(lambda: window.result_data is not None, timeout=15000)
        window.inspect.click()
        window.save.click()
        window.report.click()
        assert window.winner().model is inspected[0][1].model
        window.cancel.click()

    monkeypatch.setattr(OfflineIdentificationWindow, "exec", search)
    result = experiment._open_offline_search(replace(recording, offset=12), {}, False)
    winner = result.ranked[0]
    assert inspected[0][0].end == result.partition.test.start
    saved = load_model(file_name=str(target.with_suffix(".syspy")))
    np.testing.assert_allclose(saved.theta, winner.model.theta)
    report = json.loads(target.with_suffix(".json").read_text(encoding="utf-8"))
    assert report["test_rrse"] == pytest.approx(result.test_rrse)
    assert report["intervals"]["test"]["indices"] == [108, 132]
    assert report["ranking"][0]["validation_rrse"] == pytest.approx(winner.rrse)
    assert report["ranking"][0]["n_terms"] == winner.model.n_terms
    assert not report["exploratory"]


def test_offline_cancel_and_failure_allow_another_search(recording, qtbot):
    from concurrent.futures import Future

    from pydaq.guis.offline_identification import OfflineIdentificationWindow

    window = OfflineIdentificationWindow(
        SystemIdentification(), recording, {}, previously_seen=False
    )
    qtbot.addWidget(window)
    window.input_max.setValue(1)
    window.input_min.setValue(2)
    assert not window.start.isEnabled()
    window.input_min.setValue(1)
    window.future = Future()
    window._collect()
    window.cancel.click()
    assert window.cancel_event.is_set() and not window.cancel.isEnabled()
    window.future.set_result(None)
    window._collect()
    assert "cancelled" in window.progress_note.text()
    assert window.result_data is None and window.start.isEnabled()
    window.future = Future()
    window.future.set_exception(ValueError("No varying inputs"))
    window._collect()
    assert window.progress_note.text() == "No varying inputs"
    assert window.setup.isEnabled() and window.cancel.isEnabled()


@pytest.mark.parametrize("start", [0, 0.1])
def test_prbs_report_indices_are_json_integers(start, qtbot, tmp_path, monkeypatch):
    import json

    from PySide6.QtWidgets import QFileDialog

    from pydaq.guis.multiobjective_identification import ParetoAnalysisWindow, ParetoSetup
    from pydaq.guis.offline_identification import OfflineIdentificationWindow
    from pydaq.utils.static_identification import StaticCurve

    g = SystemIdentification(
        ts=0.01,
        start_save_time=start,
        degree=1,
        out_lag=1,
        inp_lag=1,
        ext_lsq=False,
        num_info_values=3,
    )
    u = np.random.default_rng(71).uniform(0, 4, 630)
    y = np.zeros_like(u)
    for i in range(1, len(y)):
        y[i] = 0.8 * y[i - 1] + 0.2 * u[i - 1] + 0.01 * np.sin(i)
    g.time_var = np.arange(len(u)) * 0.01
    record = g._record_for_identification(u, y)
    settings = g._comparison_settings(None)
    report = tmp_path / "report.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(report), ""))
    search = OfflineIdentificationWindow(g, record, settings, previously_seen=False)
    qtbot.addWidget(search)
    search.start.click()
    qtbot.waitUntil(lambda: search.result_data is not None, timeout=15000)
    search.export_report()
    training = json.loads(report.read_text())["intervals"]["training"]
    assert training["indices"][0] == int(start * 100)
    assert training["count"] == training["indices"][1] - training["indices"][0]
    setup = ParetoSetup(curve=StaticCurve.from_polynomial([0, 1], 0.0, 4.0, 16))
    window = ParetoAnalysisWindow(g, record, setup, previously_seen=False)
    qtbot.addWidget(window)
    window.run.click()
    qtbot.waitUntil(lambda: window.result is not None, timeout=15000)
    window._report()
    assert json.loads(report.read_text())["partitions"]["training"][0] == int(start * 100)


def test_one_candidate_budget_respects_aols_only(qtbot, recording):
    from PySide6.QtCore import Qt

    from pydaq.guis.offline_identification import OfflineIdentificationWindow

    window = OfflineIdentificationWindow(
        SystemIdentification(), recording, {}, previously_seen=False
    )
    qtbot.addWidget(window)
    for i in range(window.methods.count()):
        item = window.methods.item(i)
        item.setSelected(item.data(Qt.UserRole) == "aols")
    window.budget.setValue(1)
    candidates, total, _ = window._configuration()
    assert [item["selection_method"] for item in candidates] == ["aols"]
    assert total == 18


def test_short_budget_spans_methods_orders_and_lags(qtbot, recording):
    from PySide6.QtCore import Qt

    from pydaq.guis.offline_identification import OfflineIdentificationWindow

    window = OfflineIdentificationWindow(
        SystemIdentification(), recording, {}, previously_seen=False
    )
    qtbot.addWidget(window)
    for control, choices in [
        (window.methods, {"frols", "aols"}),
        (window.criteria, {"aic", "bic"}),
    ]:
        for i in range(control.count()):
            item = control.item(i)
            item.setSelected(item.data(Qt.UserRole) in choices)
    window.budget.setValue(4)
    sample, total, _ = window._configuration()
    assert {s["selection_method"] for s in sample[:2]} == {"frols", "aols"}
    assert {s["degree"] for s in sample} == {1, 2}
    assert max(s["inp_lag"] for s in sample) == max(s["out_lag"] for s in sample) == 3
    window.budget.setValue(64)
    all_models, _, _ = window._configuration()
    assert len(all_models) == total == len(set(map(str, all_models))) == 54
    assert sample == all_models[:4]


def test_offline_window_compares_saved_syspy_models_and_views_winner(
    qtbot, recording, tmp_path, monkeypatch
):
    from PySide6.QtWidgets import QFileDialog
    from sysidentpy.basis_function import Polynomial
    from sysidentpy.model_structure_selection import FROLS
    from sysidentpy.utils.save_load import save_model

    from pydaq.guis.offline_identification import OfflineIdentificationWindow

    saved = FROLS(ylag=1, xlag=1, basis_function=Polynomial(degree=1), info_criteria="aic")
    saved.fit(X=recording.command[:180, None], y=recording.response[:180, None])
    path = tmp_path / "reference.syspy"
    save_model(model=saved, file_name=str(path))

    experiment = SystemIdentification(
        ts=0.05, degree=1, inp_lag=1, out_lag=1, ext_lsq=False, num_info_values=3
    )
    window = OfflineIdentificationWindow(
        experiment, recording, experiment._comparison_settings(None), previously_seen=False
    )
    qtbot.addWidget(window)

    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a, **k: ([str(path)], ""))
    window.add_syspy.click()
    assert len(window.external_models) == 1
    assert "reference.syspy" in window.syspy_summary.text()

    window.clear_syspy.click()
    assert window.external_models == []
    assert "None" in window.syspy_summary.text()

    window.add_syspy.click()
    window.budget.setValue(1)
    window.start.click()
    qtbot.waitUntil(lambda: window.result_data is not None, timeout=15000)

    labels = [window.ranking.item(row, 0).text() for row in range(window.ranking.rowCount())]
    assert any("reference.syspy" in text for text in labels)

    shown = []
    monkeypatch.setattr(
        SystemIdentification, "_show_identification", lambda self, rec, fit: shown.append(fit)
    )
    window.show_winner()
    assert len(shown) == 1


def test_automatic_model_selection_lives_in_model_settings_dialog(qtbot, monkeypatch):
    from pydaq.guis.gui_helpers import apply_identification_prbs, open_sysident_config_dialog
    from pydaq.guis.system_identification_settings_widget import SysIdentConfig_W
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    window.workbench.buttons.button(3).click()
    form = window.workbench.form
    assert form.offline_selection.isHidden()

    seen = []

    def accept_with_offline(self):
        seen.append(not self.offline_selection.isHidden())
        self.offline_selection.setChecked(True)
        return 1

    monkeypatch.setattr(SysIdentConfig_W, "exec", accept_with_offline)
    open_sysident_config_dialog(form, SysIdentConfig_W)
    assert seen == [True]
    assert form.offline_selection.isChecked()
    experiment = SystemIdentification()
    apply_identification_prbs(form, experiment)
    assert experiment.offline_search is True

    form.identification_mode.setCurrentIndex(form.identification_mode.findData("live"))
    open_sysident_config_dialog(form, SysIdentConfig_W)
    assert seen == [True, False]
