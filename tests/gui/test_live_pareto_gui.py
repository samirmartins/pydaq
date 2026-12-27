from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6 import QtWidgets as W

from pydaq.guis.multiobjective_identification import ParetoSetup
from pydaq.system_identification import SystemIdentification
from pydaq.utils.identification import IdentificationRecord
from pydaq.utils.live_identification import LiveHistory, LiveModel
from pydaq.utils.static_identification import StaticCurve


def test_editing_live_merr_preserves_the_order_criterion_and_uses_the_pareto_curve(
    qtbot, monkeypatch
):
    from pydaq.guis.live_identification import LiveIdentificationWindow, SysIdentConfig_W

    experiment = SystemIdentification(degree=1, information_criterion="bic")
    curve = StaticCurve.from_polynomial([0.0, 0.5], 0.0, 5.0, 8)
    experiment.pareto_setup = ParetoSetup(curve, method="merr")

    def edit(dialog):
        dialog.ui.degree_sysid_in.setValue(2)
        assert dialog.method.currentData() == "merr"
        assert dialog.criterion.currentData() == "bic"
        assert dialog.merr_controls.isHidden()
        assert dialog.method_fields["static_weight"][0].isHidden()
        assert dialog.apply.isEnabled()
        return 1

    monkeypatch.setattr(SysIdentConfig_W, "exec", edit)
    with LiveHistory() as history:
        window = LiveIdentificationWindow(
            experiment, history, experiment._comparison_settings(None), 30
        )
        qtbot.addWidget(window)
        window.edit()
        assert window.settings["degree"] == 2
        assert window.settings["selection_method"] == "merr"
        assert window.settings["information_criterion"] == "bic"
        assert not window.settings["method_options"]


def test_changing_live_pareto_degree_keeps_the_estimator_locked(qtbot, monkeypatch):
    from pydaq.guis.live_identification import LiveIdentificationWindow, SysIdentConfig_W

    experiment = SystemIdentification(degree=1)
    experiment.pareto_setup = ParetoSetup(StaticCurve.from_polynomial([0.0, 0.5], 0.0, 5.0, 8))

    def edit(dialog):
        dialog.ui.degree_sysid_in.setValue(2)
        assert not dialog.ui.true_ext_lsq.isEnabled()
        assert not dialog.ui.esti_sysid_in.isEnabled()
        return 0

    monkeypatch.setattr(SysIdentConfig_W, "exec", edit)
    with LiveHistory() as history:
        window = LiveIdentificationWindow(
            experiment, history, experiment._comparison_settings(None), 30
        )
        qtbot.addWidget(window)
        window.edit()


@pytest.mark.parametrize("method", ["ails", "merr"])
def test_live_pareto_displays_five_weight_attempts_on_the_published_window(
    qtbot, method, tmp_path, monkeypatch
):
    from pydaq.guis.live_identification import LiveIdentificationWindow
    from pydaq.utils.live_pareto import fit_pareto_preview

    settings = dict(
        degree=1, inp_lag=1, out_lag=1, num_info_values=3, ext_lsq=False, estimator="LeastSquares"
    )
    experiment = SystemIdentification(**settings)
    curve = StaticCurve.from_polynomial([0.1, 0.51], 0.7, 4.0, 16)
    experiment.pareto_setup = ParetoSetup(curve, method=method)
    rng = np.random.default_rng(11)
    u = rng.uniform(0.7, 4.0, 90)
    y = np.r_[0.0, 0.45 * u[:-1] + 0.001 * np.sin(np.arange(89))]
    time = np.arange(len(y)) * 0.04
    record = IdentificationRecord(u, y, time, 0, 48, 75, (0.04, "simulation"), None)
    fit = fit_pareto_preview(experiment, record, settings, experiment.pareto_setup)
    attempts = sum(len(entry.equivalent_weights) for entry in fit.result.points) + len(
        fit.result.rejected
    )
    assert attempts == 6  # five weights and the independent FROLS/AIC reference
    published = LiveModel(record, fit, settings, 1, datetime.now())

    with LiveHistory() as history:
        history.append_chunk(time[:75], {"inp": u[:75], "out": y[:75]})
        window = LiveIdentificationWindow(experiment, history, settings, 36)
        qtbot.addWidget(window)
        window.render(published, "Pareto updated.")
        assert window.pareto_plot.result is fit.result
        window.pareto_plot.select(0)
        assert window.displayed.fit.selection == 0
        history.append_chunk(time[75:], {"inp": u[75:], "out": y[75:]})
        window.render(published, "Settings pending.")
        assert window.pareto_plot.result is fit.result
        assert window.displayed.fit.selection == 0
        assert window.validation_band.getRegion() == (time[48], time[74])
        assert "15 awaiting fit" in window.summary.text()

        saved = tmp_path / "live.syspy"
        results = {}
        monkeypatch.setattr(
            "pydaq.system_identification.plot_combined_results_with_metrics",
            lambda **kwargs: results.update(kwargs),
        )
        experiment._show_live_model(
            window.displayed, history, SimpleNamespace(period=0.04, block_samples=None), 0, 0
        )
        results["model_panel"]["save_model"](saved)
        from sysidentpy.utils.save_load import load_model

        chosen = window.displayed.fit
        loaded = load_model(file_name=str(saved))
        np.testing.assert_array_equal(loaded.theta, chosen.model.theta)
        np.testing.assert_array_equal(loaded.final_model, chosen.model.final_model)
        assert (
            experiment.identification_record.split
            + experiment.identification_record.validation_warmup
            == 49
        )

    def offline_search(model, source, settings, exploratory, parent):
        assert exploratory
        np.testing.assert_array_equal(source.response, y)
        return None

    monkeypatch.setattr(
        "pydaq.guis.offline_identification.open_offline_identification", offline_search
    )
    results["model_panel"]["offline"]()


@pytest.mark.parametrize("choice", ["cancel", "pareto", "offline", "decline"])
def test_live_search_only_after_acquisition_closes(monkeypatch, choice):
    from pydaq.guis import live_identification as live
    from pydaq.guis import multiobjective_identification as pareto

    curve = StaticCurve.from_polynomial([0.0, 0.5], 0.0, 5.0, 12)
    setup = ParetoSetup(curve=curve)
    experiment = SystemIdentification(save=False, start_save_time=0)
    if choice in {"cancel", "pareto"}:
        experiment.pareto_setup = setup
    experiment.automatic_prbs = False
    monkeypatch.setattr(
        experiment,
        "_live_excitation",
        lambda board: SimpleNamespace(period=0.1, block_samples=None),
    )
    seen = []
    winner = SimpleNamespace(final_model=[[1001]], theta=[0.7], n_terms=1)
    result = SimpleNamespace(ranked=[SimpleNamespace(model=winner)])

    def acquire(board, excitation, history, update):
        history.append_chunk(np.arange(32) * 0.1, {"inp": np.arange(32), "out": np.arange(32)})
        seen.append("acquisition closed")

    def configure(previous, parent, *, allow_sweep):
        assert seen == ["acquisition closed"]
        assert previous is setup and not allow_sweep
        seen.append("settings")
        return ParetoSetup(curve=curve, count=15) if choice == "pareto" else None

    def analyze(record, settings, exploratory, parent, *, setup=None):
        assert exploratory
        assert seen[0] == "acquisition closed"
        if setup:
            assert setup.count == 15
            experiment.pareto_result = result
        seen.append("search")
        return result

    monkeypatch.setattr(experiment, "_run_live_acquisition", acquire)
    monkeypatch.setattr(experiment, "_open_pareto", analyze)
    monkeypatch.setattr(experiment, "_open_offline_search", analyze)
    answer = W.QMessageBox.No if choice == "decline" else W.QMessageBox.Yes
    monkeypatch.setattr(W.QMessageBox, "question", lambda *_: answer)
    monkeypatch.setattr(pareto, "configure_pareto", configure)
    live.run_live_identification(experiment, "nidaq", {"selection_method": "frols"}, None)
    if choice in {"cancel", "decline"}:
        assert seen == (
            ["acquisition closed", "settings"] if choice == "cancel" else ["acquisition closed"]
        )
        return
    np.testing.assert_array_equal(experiment.identification_record.response, np.arange(32))
    if choice == "pareto":
        assert seen == ["acquisition closed", "settings", "search"]
    else:
        assert seen == ["acquisition closed", "search"]
        assert experiment.acquired_model is winner
        assert (experiment.final_model, experiment.theta, experiment.n_terms) == (
            [[1001]],
            [0.7],
            1,
        )


@pytest.mark.parametrize(
    "gain,expected", [(False, "2 objectives ·"), (True, "2 objectives live (gain offline)")]
)
def test_live_pareto_header_states_two_objective_preview(qtbot, gain, expected):
    from pydaq.guis.live_identification import LiveIdentificationWindow

    u = np.linspace(0, 4, 6)
    curve = StaticCurve(np.column_stack([u, u]), "measured")
    experiment = SimpleNamespace(
        ts=0.05,
        prbs_design=None,
        pareto_setup=ParetoSetup(curve=curve, gain=gain),
    )
    window = LiveIdentificationWindow(experiment, LiveHistory(), {"selection_method": "frols"}, 30)
    qtbot.addWidget(window)
    labels = [w.text() for w in window.findChildren(W.QLabel)]
    assert any(expected in text for text in labels)
