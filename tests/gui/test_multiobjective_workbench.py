import numpy as np
import pytest

from pydaq.system_identification import SystemIdentification
from pydaq.utils.identification import IdentificationRecord
from pydaq.utils.static_identification import StaticCurve


def test_incompatible_sysidentpy_stops_pareto_before_acquisition(qtbot, monkeypatch):
    import sysidentpy

    from pydaq.guis.multiobjective_identification import ParetoSetup
    from pydaq.guis.workbench import identification_split_problem
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    monkeypatch.setattr(sysidentpy, "__version__", "0.9.1")
    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    window.workbench.buttons.button(3).click()
    form = window.workbench.form
    form.pareto_setup = ParetoSetup(StaticCurve.from_polynomial([0.0, 0.5], 0.0, 5.0, 25))
    form.multiobjective.setChecked(True)
    issue = identification_split_problem(form)
    assert issue and "0.9.1" in issue and "sysidentpy==0.9.2" in issue
    model = SystemIdentification()
    model.pareto_setup = form.pareto_setup
    with pytest.raises(ValueError, match="sysidentpy==0.9.2"):
        model._validate_identification_options()
    with pytest.raises(ValueError, match="sysidentpy==0.9.2"):
        SystemIdentification(selection_method="merr")._validate_identification_options()


def test_pareto_configuration_builds_a_theoretical_curve(qtbot):
    from pydaq.guis.multiobjective_identification import ParetoConfigDialog

    window = ParetoConfigDialog()
    qtbot.addWidget(window)
    window.source.setCurrentIndex(window.source.findData("theoretical"))
    window.coefficients.setText("0.1, 0.5, 0.01")
    window.gain.setChecked(True)
    setup = window.settings()
    assert setup.count == 21 and setup.preview_count == 5
    assert setup.curve.source == "Theoretical" and setup.curve.has_gain


def test_pareto_table_selection_updates_the_curves_and_locks_one_test(qtbot):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QLabel

    from pydaq.guis.multiobjective_identification import ParetoAnalysisWindow, ParetoSetup

    rng = np.random.default_rng(4)
    x = rng.uniform(1.0, 4.0, 120)
    y = np.r_[0.0, 0.45 * x[:-1] + 0.002 * rng.normal(size=len(x) - 1)]
    record = IdentificationRecord(
        x, y, np.arange(len(x)) * 0.04, 0, 90, len(x), (0.04, "simulation"), None
    )
    curve = StaticCurve.from_polynomial([0.0, 0.4, 0.035], 1.0, 4.0, 25)
    experiment = SystemIdentification(
        degree=1, inp_lag=1, out_lag=1, ext_lsq=False, num_info_values=3
    )
    experiment.ni_timing = SimpleNamespace(simulated=True)
    window = ParetoAnalysisWindow(
        experiment, record, ParetoSetup(curve=curve, count=5), previously_seen=False
    )
    qtbot.addWidget(window)
    window.show()
    assert any("Simulated NI-DAQ" in label.text() for label in window.findChildren(QLabel))
    window.run.click()
    qtbot.waitUntil(lambda: window.result is not None, timeout=15000)
    assert window.plot.table.rowCount() > 1
    window.plot.table.selectRow(0)
    assert window.plot.selected == 0
    point = window.result.points[0]
    np.testing.assert_allclose(window.plot.static_curve.getData()[1], point.static_prediction)
    assert window.plot.views.count() == 3
    assert window.plot.views.tabText(2) == "03 Model test"
    assert window.test_tab.isAncestorOf(window.test_button)
    assert not hasattr(window, "keep")
    assert window.selected_model is point.candidate.model
    assert window.test_plot.isHidden()
    assert window.test_diagnostics.isHidden()
    window.test_button.click()
    qtbot.waitUntil(
        lambda: window.tested_index is not None and not window.timer.isActive(), timeout=15000
    )
    assert "Reserved test RRSE" in window.test_label.text()
    assert "RMSE" in window.test_label.text() and "MAE" in window.test_label.text()
    assert not window.test_plot.isHidden()
    assert not window.test_diagnostics.isHidden()
    assert len(window.test_observed.getData()[1]) > 0
    assert len(window.test_forecast.getData()[1]) == len(window.test_observed.getData()[1])
    np.testing.assert_allclose(window.test_static_forecast.getData()[1], point.static_prediction)
    window.plot.table.selectRow(1)
    assert not window.test_button.isEnabled()
    assert window.tested_index == 0
    assert window.selected_model is point.candidate.model


def test_workbench_passes_the_configured_family_to_identification(qtbot):
    from pydaq.guis.gui_helpers import apply_identification_prbs
    from pydaq.guis.multiobjective_identification import ParetoSetup
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    for board in (0, 1):
        window.workbench.family.setCurrentIndex(board)
        window.workbench.buttons.button(3).click()
        form = window.workbench.form
        curve = StaticCurve.from_polynomial([0.0, 0.5], 0.0, 5.0, 12)
        form.pareto_setup = ParetoSetup(curve=curve)
        form.multiobjective.setChecked(True)
        experiment = SystemIdentification()
        apply_identification_prbs(form, experiment)
        assert experiment.pareto_setup.curve is curve
        assert not experiment.offline_search


def test_pareto_settings_override_single_model_options_only_for_acquisition(qtbot):
    from pydaq.guis.gui_helpers import identification_model_arguments
    from pydaq.guis.multiobjective_identification import ParetoSetup
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    window.workbench.buttons.button(3).click()
    form = window.workbench.form
    form.identification_options = dict(selection_method="merr", merr_static_curve="missing.dat")
    form.pareto_setup = ParetoSetup(StaticCurve.from_polynomial([0.0, 0.5], 0.0, 5.0, 12))
    form.multiobjective.setChecked(True)
    settings = identification_model_arguments(form)
    SystemIdentification(**settings)._validate_identification_options()
    assert settings["selection_method"] == "frols"
    form.multiobjective.setChecked(False)
    assert identification_model_arguments(form)["merr_static_curve"] == "missing.dat"


def test_pareto_settings_can_defer_an_automatic_curve_until_start(qtbot):
    from pydaq.guis.multiobjective_identification import ParetoConfigDialog

    cfg = ParetoConfigDialog()
    qtbot.addWidget(cfg)
    cfg.source.setCurrentIndex(cfg.source.findData("sweep"))
    cfg.points.setValue(8)
    cfg.return_sweep.setChecked(True)
    cfg.branch.setCurrentIndex(cfg.branch.findData("descending"))
    prepared = cfg.settings()
    assert prepared.curve is None
    assert prepared.sweep.points == 8
    assert prepared.sweep.branch == "descending"


def test_imported_curve_preview_preserves_path_order_and_checks_excitation_coverage(
    qtbot, tmp_path
):
    from pydaq.guis.multiobjective_identification import ParetoConfigDialog

    samples = np.array([[4.0, 2.0], [3.0, 1.5], [2.0, 1.0], [1.0, 0.5]])
    path = tmp_path / "descending.dat"
    np.savetxt(path, samples)
    dialog = ParetoConfigDialog(excitation_range=(0.0, 5.0))
    qtbot.addWidget(dialog)
    assert dialog.source.currentData() == "sweep"
    dialog.source.setCurrentIndex(dialog.source.findData("imported"))
    dialog.file.setText(str(path))
    dialog.file.editingFinished.emit()

    assert dialog.curve_preview.rowCount() == 4
    assert [float(dialog.curve_preview.item(i, 1).text()) for i in range(4)] == [4.0, 3.0, 2.0, 1.0]
    assert [dialog.curve_preview.item(i, 3).text() for i in range(4)] == [
        "Training",
        "Validation",
        "Validation",
        "Training",
    ]
    assert "1–4 V" in dialog.coverage.text()
    assert "0–5 V" in dialog.coverage.text()
    assert "does not cover" in dialog.coverage.text()


def test_pareto_config_dialog_hides_advanced_options_by_default_and_toggles_cleanly(qtbot):
    from pydaq.guis.multiobjective_identification import ParetoConfigDialog

    dialog = ParetoConfigDialog(allow_sweep=False)
    qtbot.addWidget(dialog)
    dialog.show()
    assert not dialog.advanced_toggle.isChecked()
    assert not dialog.advanced_panel.isVisible()
    assert dialog.apply_button.text() == "Apply"
    assert dialog.cancel_button.text() == "Cancel"
    dialog.advanced_toggle.setChecked(True)
    assert dialog.advanced_panel.isVisible()
    # Offline mode (allow_sweep=False) hides live preview weights.
    assert not dialog.preview_count.isVisible()

    # MERR shows discreet interpolation note; sweep hides manual hold fields and sets auto_hold=True.
    dialog_sweep = ParetoConfigDialog(allow_sweep=True)
    qtbot.addWidget(dialog_sweep)
    dialog_sweep.show()
    dialog_sweep.method.setCurrentIndex(dialog_sweep.method.findData("merr"))
    dialog_sweep.source.setCurrentIndex(dialog_sweep.source.findData("sweep"))
    dialog_sweep.advanced_toggle.setChecked(True)
    assert "interpolates static training points" in dialog_sweep.coverage.text()
    assert not dialog_sweep.minimum_hold.isVisible()
    assert not dialog_sweep.maximum_hold.isVisible()
    assert dialog_sweep.settings().sweep.auto_hold is True


def test_resolve_sweep_settings_auto_tunes_hold_from_prbs_or_step_probe():
    from types import SimpleNamespace

    from pydaq.guis.multiobjective_identification import _resolve_sweep_settings
    from pydaq.utils.static_identification import StaticSweepSettings

    base = StaticSweepSettings(0.0, 5.0, 15, auto_hold=True)
    # 1. Reuses settling time already measured by Auto-PRBS
    exp_with_prbs = SimpleNamespace(ts=0.01, prbs_selection=SimpleNamespace(settling_time=0.15))
    tuned = _resolve_sweep_settings(exp_with_prbs, "arduino", base)
    assert tuned.min_hold == pytest.approx(0.225)
    assert tuned.max_hold == pytest.approx(0.9)

    # 2. Probes step settling time when no prior PRBS selection exists
    probed = []
    exp_probe = SimpleNamespace(
        ts=0.01,
        prbs_selection=None,
        _probe_step_settling_time=lambda period, **kw: (probed.append((period, kw)), 2.0)[1],
    )
    tuned2 = _resolve_sweep_settings(exp_probe, "arduino", base)
    assert len(probed) == 1
    assert tuned2.min_hold == pytest.approx(3.0)
    assert tuned2.max_hold == pytest.approx(12.0)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("reuse_selection", [True, False])
def test_resolve_sweep_settings_auto_tunes_for_the_actual_sample_period(board, reuse_selection):
    from types import SimpleNamespace

    from pydaq.guis.multiobjective_identification import _resolve_sweep_settings
    from pydaq.utils.static_identification import StaticSweepSettings

    base = StaticSweepSettings(0.0, 5.0, 15, auto_hold=True)
    probed = []
    if reuse_selection:
        experiment = SimpleNamespace(ts=1.0, prbs_selection=SimpleNamespace(settling_time=0.05))
    else:

        def probe(period, **kwargs):
            probed.append((period, kwargs))
            return 0.05

        experiment = SimpleNamespace(ts=1.0, prbs_selection=None, _probe_step_settling_time=probe)

    tuned = _resolve_sweep_settings(experiment, board, base)
    sweep = tuned.plan(1.0, arduino=board == "arduino")

    assert tuned.max_hold >= 5.0
    assert sweep.window == 2
    if not reuse_selection:
        assert [period for period, _ in probed] == [1.0]


def test_resolve_sweep_settings_keeps_an_unprobed_automatic_sweep_plannable():
    from types import SimpleNamespace

    from pydaq.guis.multiobjective_identification import _resolve_sweep_settings
    from pydaq.utils.static_identification import StaticSweepSettings

    base = StaticSweepSettings(0.0, 5.0, 15, auto_hold=True)
    experiment = SimpleNamespace(
        ts=2.0,
        prbs_selection=None,
        _probe_step_settling_time=lambda *args, **kwargs: None,
    )

    resolved = _resolve_sweep_settings(experiment, "nidaq", base)
    sweep = resolved.plan(2.0, arduino=False)

    assert sweep.window == 2
    assert sweep.settings.max_hold == pytest.approx(10.0)


def test_static_sweep_only_forwards_the_configured_session_duration(monkeypatch):
    from types import SimpleNamespace

    from pydaq.guis import multiobjective_identification as module

    captured = {}

    class FakeExperiment:
        identification_error = None

        def __init__(self, **kwargs):
            captured.update(kwargs)
            self.save = kwargs.get("save", False)

    monkeypatch.setattr("pydaq.system_identification.SystemIdentification", FakeExperiment)
    monkeypatch.setattr(module, "measure_static_curve", lambda *args, **kwargs: None)
    form = SimpleNamespace(
        ai_channel_combo=SimpleNamespace(currentText=lambda: "A0"),
        ao_channel_combo=SimpleNamespace(currentText=lambda: "D9"),
        device_combo=SimpleNamespace(currentData=lambda: "COM1"),
        adc_profile=SimpleNamespace(currentData=lambda: "precision"),
        Ts_in=SimpleNamespace(value=lambda: 1.0),
        sesh_dur_in=SimpleNamespace(value=lambda: 100.0),
        yes_save_radio=SimpleNamespace(isChecked=lambda: False),
        path_line_edit=SimpleNamespace(text=lambda: ""),
        pareto_setup=object(),
    )

    module.run_workbench_static_sweep(form)

    assert captured["session_duration"] == 100.0


def test_workbench_rejects_a_curve_that_misses_the_configured_excitation_range(qtbot):
    from pydaq.guis.multiobjective_identification import ParetoSetup
    from pydaq.guis.workbench import identification_split_problem
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    window.workbench.buttons.button(3).click()
    form = window.workbench.form
    form.pareto_setup = ParetoSetup(StaticCurve.from_polynomial([0.0, 1.0], 0.0, 4.0, 12))
    form.multiobjective.setChecked(True)
    assert "does not cover" in identification_split_problem(form)


def test_theoretical_static_curve_reports_agreement_on_optional_experimental_data(qtbot, tmp_path):
    from pydaq.guis.multiobjective_identification import ParetoAnalysisWindow, ParetoConfigDialog

    path = tmp_path / "check.dat"
    levels = np.array([1.0, 1.4, 2.7, 3.2, 4.0])
    np.savetxt(path, np.column_stack((levels, 0.6 * levels + 0.1)))
    config = ParetoConfigDialog()
    qtbot.addWidget(config)
    config.source.setCurrentIndex(config.source.findData("theoretical"))
    config.coefficients.setText("0, 0.6")
    config.experimental_file.setText(str(path))
    setup = config.settings()
    assert setup.experimental_curve.source == "Imported"
    assert setup.theory_agreement.rmse == pytest.approx(0.1)
    u = np.random.default_rng(4).uniform(1.0, 4.0, 120)
    y = np.r_[0.0, 0.45 * u[:-1]]
    record = IdentificationRecord(
        u, y, np.arange(len(u)) * 0.04, 0, 90, len(u), (0.04, "simulation"), None
    )
    window = ParetoAnalysisWindow(
        SystemIdentification(degree=1), record, setup, previously_seen=False
    )
    qtbot.addWidget(window)
    assert "0.1 V" in window.theory_check.text()
    assert "5 measured" in window.theory_check.text()


def test_pareto_plot_splits_front_and_model_fit_into_two_tabs(qtbot):
    from PySide6.QtWidgets import QTabWidget

    from pydaq.guis.multiobjective_identification import ParetoPlot

    full = ParetoPlot()
    compact = ParetoPlot(compact=True)
    qtbot.addWidget(full)
    qtbot.addWidget(compact)

    assert isinstance(full.views, QTabWidget)
    assert full.views.count() == 2
    assert full.views.tabText(0) == "01 Pareto front (validation)"
    assert full.views.tabText(1) == "02 Model fit (validation)"
    front_tab, fit_tab = full.views.widget(0), full.views.widget(1)
    assert front_tab.isAncestorOf(full.front_plot)
    assert front_tab.isAncestorOf(full.table)
    assert front_tab.isAncestorOf(full.best_dynamic)
    assert fit_tab.isAncestorOf(full.details)
    assert fit_tab.isAncestorOf(full.diagnostics)
    assert not front_tab.isAncestorOf(full.summary)
    assert not fit_tab.isAncestorOf(full.summary)
    assert compact.views is None


def test_pareto_analysis_window_keeps_selection_across_tabs_and_readable_heights(qtbot):
    from pydaq.guis.multiobjective_identification import ParetoAnalysisWindow, ParetoSetup

    rng = np.random.default_rng(4)
    x = rng.uniform(1.0, 4.0, 120)
    y = np.r_[0.0, 0.45 * x[:-1] + 0.002 * rng.normal(size=len(x) - 1)]
    record = IdentificationRecord(
        x, y, np.arange(len(x)) * 0.04, 0, 90, len(x), (0.04, "simulation"), None
    )
    curve = StaticCurve.from_polynomial([0.0, 0.4, 0.035], 1.0, 4.0, 25)
    experiment = SystemIdentification(
        degree=1, inp_lag=1, out_lag=1, ext_lsq=False, num_info_values=3
    )
    window = ParetoAnalysisWindow(
        experiment, record, ParetoSetup(curve=curve, count=5), previously_seen=False
    )
    qtbot.addWidget(window)
    window.show()
    qtbot.waitExposed(window)
    window.run.click()
    qtbot.waitUntil(lambda: window.result is not None, timeout=15000)

    window.plot.views.setCurrentIndex(0)
    qtbot.wait(20)
    assert window.plot.front_plot.height() >= 250
    assert window.plot.table.height() >= 250

    window.plot.table.selectRow(0)
    selected_summary = window.plot.summary.text()
    window.plot.views.setCurrentIndex(1)
    qtbot.wait(20)
    assert window.plot.selected == 0
    assert window.plot.summary.text() == selected_summary
    assert window.plot.details.height() >= 300
    np.testing.assert_allclose(
        window.plot.static_curve.getData()[1], window.result.points[0].static_prediction
    )


def test_pareto_window_hides_inapplicable_actions_and_groups_exports(qtbot):
    from pydaq.guis.multiobjective_identification import ParetoAnalysisWindow, ParetoSetup

    rng = np.random.default_rng(4)
    x = rng.uniform(1.0, 4.0, 120)
    y = np.r_[0.0, 0.45 * x[:-1] + 0.002 * rng.normal(size=len(x) - 1)]
    record = IdentificationRecord(
        x, y, np.arange(len(x)) * 0.04, 0, 90, len(x), (0.04, "simulation"), None
    )
    curve = StaticCurve.from_polynomial([0.0, 0.4, 0.035], 1.0, 4.0, 25)

    ails_exploratory = ParetoAnalysisWindow(
        SystemIdentification(degree=1),
        record,
        ParetoSetup(curve=curve, method="ails", count=5),
        previously_seen=True,
    )
    qtbot.addWidget(ails_exploratory)
    assert ails_exploratory.refine.isHidden()
    assert ails_exploratory.test_button.isHidden()
    assert ails_exploratory.export_button.menu() is not None
    assert [a.text() for a in ails_exploratory.export_button.menu().actions()] == [
        "Save model (.syspy)…",
        "Export Pareto report (.json)…",
    ]
    assert not ails_exploratory.export_button.isEnabled()

    merr_reserved = ParetoAnalysisWindow(
        SystemIdentification(degree=1),
        record,
        ParetoSetup(curve=curve, method="merr", count=5),
        previously_seen=False,
    )
    qtbot.addWidget(merr_reserved)
    assert not merr_reserved.refine.isHidden()
    assert not merr_reserved.test_button.isHidden()


def test_workbench_hides_pareto_buttons_until_needed_and_labels_model_settings(qtbot):
    from pydaq.guis.multiobjective_identification import ParetoSetup
    from pydaq.pydaq_global import PYDAQ_Global_GUI
    from pydaq.utils.static_identification import StaticSweepSettings

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    window.workbench.buttons.button(3).click()
    form = window.workbench.form

    assert form.system_settings_button.text() == "Model settings"
    assert form.configure_pareto.isHidden()
    assert form.run_static_sweep.isHidden()

    form.multiobjective.setChecked(True)
    assert not form.configure_pareto.isHidden()
    assert form.pareto_setup is not None and form.pareto_setup.sweep is not None
    assert not form.run_static_sweep.isHidden()

    form.pareto_setup = ParetoSetup(
        sweep=StaticSweepSettings(0.0, 5.0, 10, 0.5, 4.0, 0.02, False, "ascending")
    )
    window.workbench.sync()
    assert not form.run_static_sweep.isHidden()

    form.multiobjective.setChecked(False)
    assert form.configure_pareto.isHidden()
    assert form.run_static_sweep.isHidden()


def test_pareto_dialog_preserves_sweep_points_when_reopened_with_measured_curve(qtbot):
    from pydaq.guis.multiobjective_identification import ParetoConfigDialog, ParetoSetup
    from pydaq.utils.static_identification import StaticSweepSettings

    measured = StaticCurve.from_polynomial([0.0, 0.5], 1.0, 4.0, 8)
    sweep = StaticSweepSettings(
        1.0,
        4.0,
        points=8,
        min_hold=0.6,
        max_hold=5.0,
        tolerance=0.03,
        return_sweep=True,
        branch="descending",
        auto_hold=True,
    )
    dialog = ParetoConfigDialog(ParetoSetup(curve=measured, sweep=sweep))
    qtbot.addWidget(dialog)
    assert dialog.source.currentData() == "stored"

    # Switching back to automatic sweep must retain the previous sweep parameters instead of resetting to 25.
    dialog.source.setCurrentIndex(dialog.source.findData("sweep"))
    assert dialog.points.value() == 8
    assert dialog.low.value() == pytest.approx(1.0)
    assert dialog.high.value() == pytest.approx(4.0)
    assert dialog.tolerance.value() == pytest.approx(0.03)
    assert dialog.return_sweep.isChecked()
    assert dialog.branch.currentData() == "descending"
    assert dialog.settings().sweep.points == 8

    # Switching to theoretical, editing points, and returning to sweep preserves the last sweep value.
    dialog.source.setCurrentIndex(dialog.source.findData("theoretical"))
    dialog.points.setValue(40)
    dialog.source.setCurrentIndex(dialog.source.findData("sweep"))
    assert dialog.points.value() == 8


def test_pareto_dialog_validates_operating_points_without_silent_reset(qtbot):
    from pydaq.guis.multiobjective_identification import ParetoConfigDialog

    dialog = ParetoConfigDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.source.setCurrentIndex(dialog.source.findData("sweep"))
    dialog.advanced_toggle.setChecked(True)

    # Typing an invalid value like 2 must not silently revert to 25 on focus-out or Apply.
    dialog.points.setFocus()
    dialog.points.selectAll()
    qtbot.keyClicks(dialog.points, "2")
    dialog.apply_button.setFocus()
    qtbot.wait(10)
    assert dialog.points.value() == 2
    assert dialog.points.lineEdit().text() == "2"

    dialog.accept()
    assert dialog.result() == 0
    assert not dialog.note.isHidden()
    assert "4" in dialog.note.text() and "61" in dialog.note.text()

    # Valid boundary values propagate intact.
    for valid in (4, 8, 61):
        dialog.points.setValue(valid)
        assert dialog.settings().sweep.points == valid


def test_pareto_dialog_sweep_points_reach_static_sweep_levels(qtbot, monkeypatch):
    from pydaq.guis import multiobjective_identification as mod
    from pydaq.guis.multiobjective_identification import ParetoConfigDialog

    dialog = ParetoConfigDialog()
    qtbot.addWidget(dialog)
    dialog.source.setCurrentIndex(dialog.source.findData("sweep"))
    dialog.low.setValue(1.0)
    dialog.high.setValue(4.0)
    dialog.points.setValue(7)
    setup = dialog.settings()

    seen_levels = []
    experiment = SystemIdentification(device="Dev1", ts=0.04, save=False)

    def fake_run(board, sweep, history, update):
        seen_levels.append(len(sweep.levels))
        experiment.identification_error = "stop"

    monkeypatch.setattr(experiment, "_run_live_acquisition", fake_run)
    monkeypatch.setattr(experiment, "_probe_step_settling_time", lambda *a, **kw: None)
    mod.measure_static_curve(experiment, "nidaq", setup, standalone=False)
    assert seen_levels == [7]
