from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6 import QtWidgets as W

from pydaq.system_identification import SystemIdentification
from pydaq.utils.identification import IdentificationFit, IdentificationRecord
from pydaq.utils.live_identification import LiveHistory, LiveModel


def test_workbench_offers_live_and_fixed_identification(qtbot):
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    for index in (0, 1):
        desk.family.setCurrentIndex(index)
        desk.buttons.button(3).click()
        mode = desk.form.identification_mode
        assert isinstance(mode, W.QComboBox)
        assert mode.currentData() == "fixed"
        assert desk.form.sesh_dur_in.isEnabled()
        mode.setCurrentIndex(mode.findData("live"))
        assert mode.currentText() == "Live identification"
        assert not desk.form.sesh_dur_in.isEnabled()
        mode.setCurrentIndex(mode.findData("fixed"))
        assert desk.form.sesh_dur_in.isEnabled()


def test_live_plot_keeps_the_last_published_partitions_when_new_data_arrive(qtbot):
    from pydaq.guis.live_identification import LiveIdentificationWindow

    t = np.arange(32) * 0.05
    command, response = t % 0.3, np.sin(t)
    record = IdentificationRecord(
        command[:24], response[:24], t[:24], 0, 16, 24, (0.05, "simulated"), None
    )
    model = SimpleNamespace(
        basis_function=SimpleNamespace(label="Polynomial"),
        info_criteria="aic",
        max_lag=1,
        n_terms=2,
    )
    published = LiveModel(
        record, IdentificationFit(model, response[16:24], 0.2, "frols"), {}, 1, datetime.now()
    )
    with LiveHistory() as history:
        history.append_chunk(t[:24], {"inp": command[:24], "out": response[:24]})
        window = LiveIdentificationWindow(SystemIdentification(), history, {}, 30)
        qtbot.addWidget(window)
        window.render(published, "Model updated.")
        assert window.validation_band.getRegion() == (t[16], t[23])
        assert window.split_line.value() == t[16]
        assert "16 training" in window.summary.text() and "7 validation" in window.summary.text()
        history.append_chunk(t[24:], {"inp": command[24:], "out": response[24:]})
        window.render(published, "Settings pending.")
        assert window.validation_band.getRegion() == (t[16], t[23])
        assert window.split_line.value() == t[16]
        assert "8 awaiting fit" in window.summary.text()
        assert window.status.text() == "Settings pending."
        window.render(published, "Fit failed", revision=2)
        assert "previous settings" in window.status.text() and "Fit failed" in window.status.text()
        assert window.keep.isEnabled()
        window.render(published, "Model updated.", revision=1)
        assert "previous settings" not in window.status.text()


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("stop", ["keep", "lost connection"])
def test_live_update_uses_confirmed_clock_last_window_and_visible_fit(
    qtbot, monkeypatch, tmp_path, stop, board
):
    from pydaq.guis import live_identification as live
    from pydaq.utils.live_identification import LiveExcitation

    experiment = SystemIdentification(
        save=True,
        start_save_time=0,
        degree=1,
        inp_lag=1,
        out_lag=1,
        num_info_values=3,
        ext_lsq=False,
    )
    experiment.path = str(tmp_path)
    u = np.random.default_rng(6).uniform(0, 4, 120)
    y = np.r_[0.0, 0.5 * u[:-1]] + 0.002 * np.sin(np.arange(120))
    excitation = LiveExcitation(u, 0.04, None)
    monkeypatch.setattr(experiment, "_live_excitation", lambda board: excitation)
    monkeypatch.setattr(
        "pydaq.system_identification.plot_combined_results_with_metrics", lambda **kw: None
    )
    stopped = []
    session = SimpleNamespace(request_stop=lambda: stopped.append(True))
    selected = []

    shown = []
    real_show = live.LiveIdentificationWindow.show

    def capture_show(self):
        shown.append(self)
        return real_show(self)

    monkeypatch.setattr(live.LiveIdentificationWindow, "show", capture_show)

    def acquire(board, signal, history, update):
        experiment._session = session
        window = shown[-1]
        assert window.isVisible()
        assert window.plot.panel("input").getAxis("right").isVisible() == (board == "arduino")
        window.scope.setCurrentIndex(window.scope.findData("last"))
        window.samples.setValue(80)
        window.percent.setValue(25)
        window.edit()
        signal.period = 0.05
        history.append_chunk(np.arange(120) * 0.05, {"inp": u, "out": y})
        update(session)

        def published():
            update(session)
            return window.displayed is not None

        qtbot.waitUntil(published, timeout=10000)
        selected.append(window.displayed.fit.model)
        assert window.validation_band.getRegion() == (5.0, 119 * 0.05)
        if stop == "keep":
            window.keep.click()
        else:
            experiment.identification_error = stop
            window.stop(False)
        update(session)

    monkeypatch.setattr(experiment, "_run_live_acquisition", acquire)
    live.run_live_identification(experiment, board, experiment._comparison_settings(None), None)
    assert stopped and experiment.acquired_model is selected[0]
    assert experiment.identification_error == (None if stop == "keep" else stop)
    record = experiment.identification_record
    assert (record.offset, record.split, record.end) == (40, 60, 80)
    assert record.sampling[0] == 0.05
    from pathlib import Path

    np.testing.assert_allclose(np.loadtxt(Path(experiment.path) / "output.dat"), y)


def test_stop_without_a_model_and_refused_preflight(monkeypatch):
    from pydaq.guis import live_identification as live

    experiment = SystemIdentification(save=False, ts=0.04, start_save_time=0)
    with pytest.raises(ValueError, match="FROLS or AOLS"):
        live.run_live_identification(experiment, "arduino", {"selection_method": "merr"}, None)
    attempts = []
    experiment.automatic_prbs = True
    monkeypatch.setattr(
        experiment,
        "_automatic_prbs_preflight",
        lambda period, arduino: attempts.append((period, arduino)),
    )
    live.run_live_identification(experiment, "arduino", {}, None)
    assert attempts == [(0.04, True)]
    experiment.automatic_prbs = False

    shown = []
    real_show = live.LiveIdentificationWindow.show

    def capture_show(self):
        shown.append(self)
        return real_show(self)

    monkeypatch.setattr(live.LiveIdentificationWindow, "show", capture_show)

    def acquire(board, signal, history, update):
        window = shown[-1]
        assert window.isVisible()
        window.render(None, "Waiting")
        assert not window.keep.isEnabled()
        window.reject()

    monkeypatch.setattr(experiment, "_run_live_acquisition", acquire)
    live.run_live_identification(experiment, "arduino", {}, None)
    assert "No valid model" in experiment.identification_error
    import shiboken6

    assert not shiboken6.isValid(shown[-1])


def test_live_window_reports_period_and_dynamics_from_measured_step(qtbot):
    from pydaq.guis.live_identification import LiveIdentificationWindow
    from pydaq.utils.prbs_design import PRBSSelection, design_prbs

    experiment = SystemIdentification(ts=0.04)
    plan = experiment.prbs_design = design_prbs(1.2, 4.8, 0.04, 20.0)
    experiment.prbs_selection = PRBSSelection(plan, 1.2, 4.8, "Automatic step")
    with LiveHistory() as history:
        window = LiveIdentificationWindow(experiment, history, {}, 30)
        qtbot.addWidget(window)
        (text,) = [
            label.text()
            for label in window.findChildren(W.QLabel)
            if label.text().startswith("Automatic PRBS")
        ]
        assert "τ 1.2 s" in text and "Settling 4.8 s" in text
        assert f"{plan.bits} bits" in text and f"{plan.duration:g} s per period" in text


def test_last_x_samples_displays_only_the_last_x_samples_in_plot(qtbot):
    from pydaq.guis.live_identification import LiveIdentificationWindow

    t = np.arange(120) * 0.05
    u = np.sin(t)
    y = np.cos(t)
    record = IdentificationRecord(u[:100], y[:100], t[:100], 0, 75, 100, (0.05, "simulated"), None)
    model = SimpleNamespace(
        basis_function=SimpleNamespace(label="Polynomial"),
        info_criteria="aic",
        max_lag=1,
        n_terms=2,
    )
    old_published = LiveModel(
        record, IdentificationFit(model, y[75:100], 0.15, "frols"), {}, 1, datetime.now()
    )
    with LiveHistory() as history:
        history.append_chunk(t, {"inp": u, "out": y})
        window = LiveIdentificationWindow(SystemIdentification(), history, {}, 25)
        qtbot.addWidget(window)
        window.scope.setCurrentIndex(window.scope.findData("last"))
        window.samples.setValue(30)

        window.render(None, "Waiting.")
        tx, _ = window.plot._curves["output"].getData()
        assert len(tx) == 30
        assert tx[0] == pytest.approx(t[90]) and tx[-1] == pytest.approx(t[119])

        window.render(old_published, "Settings pending.")
        tx, _ = window.plot._curves["output"].getData()
        px, _ = window.plot._curves["prediction"].getData()
        assert tx[0] == pytest.approx(t[90]) and tx[-1] == pytest.approx(t[119])
        assert px[0] >= t[90]
        assert window.validation_band.getRegion()[0] >= t[90]

        window.scope.setCurrentIndex(window.scope.findData("all"))
        window.render(old_published, "Model updated.")
        tx_all, _ = window.plot._curves["output"].getData()
        assert tx_all[0] == pytest.approx(t[0])


def test_live_window_displays_model_equation_and_rrse_trend(qtbot):
    from pydaq.guis.live_identification import LiveIdentificationWindow

    t = np.arange(80) * 0.05
    u = np.random.default_rng(7).uniform(0, 4, 80)
    y = np.r_[0.0, 0.5 * u[:-1]]
    record = IdentificationRecord(u, y, t, 0, 60, 80, (0.05, "simulated"), None)
    experiment = SystemIdentification(
        degree=1, inp_lag=1, out_lag=1, num_info_values=2, ext_lsq=False
    )
    fit1 = experiment._fit_live_record(record, experiment._comparison_settings(None))
    pub1 = LiveModel(
        record,
        IdentificationFit(fit1.model, fit1.prediction, 0.20, fit1.method),
        {},
        1,
        datetime.now(),
    )
    pub2 = LiveModel(
        record,
        IdentificationFit(fit1.model, fit1.prediction, 0.10, fit1.method),
        {},
        1,
        datetime.now(),
    )
    pub3 = LiveModel(
        record,
        IdentificationFit(fit1.model, fit1.prediction, 0.15, fit1.method),
        {},
        1,
        datetime.now(),
    )

    with LiveHistory() as history:
        history.append_chunk(t, {"inp": u, "out": y})
        window = LiveIdentificationWindow(experiment, history, {}, 25)
        qtbot.addWidget(window)
        window.render(None, "Waiting.")
        assert "Waiting" in window.equation_label.text()

        window.render(pub1, "Model updated.")
        assert "y<sub>k</sub>" in window.equation_label.text()
        assert "(↓)" not in window.summary.text()

        window.render(pub2, "Model updated.")
        assert "(↓)" in window.summary.text()

        window.render(pub3, "Model updated.")
        assert "(↑)" in window.summary.text()


def test_live_window_splits_output_and_input_into_synced_panels(qtbot):
    from pydaq.guis.live_identification import LiveIdentificationWindow

    with LiveHistory() as history:
        window = LiveIdentificationWindow(SystemIdentification(), history, {}, 25)
        qtbot.addWidget(window)
        out_panel = window.plot.panel("live")
        inp_panel = window.plot.panel("input")
        assert out_panel is not inp_panel
        assert inp_panel.getViewBox().linkedView(0) is out_panel.getViewBox()
        assert window.plot._curves["output"] in out_panel.listDataItems()
        assert window.plot._curves["prediction"] in out_panel.listDataItems()
        assert window.plot._curves["input"] in inp_panel.listDataItems()
        assert window.plot._curves["input"] not in out_panel.listDataItems()


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_live_identification_fits_from_ten_samples_regardless_of_prbs_block_length(
    qtbot, monkeypatch, board
):
    from pydaq.guis import live_identification as live
    from pydaq.utils.live_identification import LiveExcitation

    experiment = SystemIdentification(
        save=False,
        start_save_time=0,
        degree=1,
        inp_lag=1,
        out_lag=1,
        num_info_values=3,
        ext_lsq=False,
    )
    # Simulate an 11-bit PRBS (block_samples=2047) with only 100 samples acquired and Last X = 100.
    u = np.random.default_rng(7).choice([0.0, 5.0], size=2047)
    excitation = LiveExcitation(u, 0.01, 2047, arduino=board == "arduino")
    monkeypatch.setattr(experiment, "_live_excitation", lambda target_board: excitation)
    shown = []
    real_show = live.LiveIdentificationWindow.show

    def capture_show(self):
        shown.append(self)
        return real_show(self)

    monkeypatch.setattr(live.LiveIdentificationWindow, "show", capture_show)

    def acquire(target_board, signal, history, update):
        session = SimpleNamespace(request_stop=lambda: None)
        window = shown[-1]
        assert window.samples.minimum() == 10
        window.scope.setCurrentIndex(window.scope.findData("last"))
        window.samples.setValue(100)
        window.percent.setValue(30)

        # Acquire 100 samples (far shorter than 2 * 2047) and verify live fit succeeds with exact 70/30 split.
        sample_u = u[:100]
        sample_y = np.r_[0.0, 0.5 * sample_u[:-1]] + 0.001 * np.sin(np.arange(100))
        history.append_chunk(np.arange(100) * 0.01, {"inp": sample_u, "out": sample_y})
        update(session)
        qtbot.waitUntil(lambda: (update(session), window.displayed is not None)[1], timeout=5000)
        record = window.displayed.record
        assert (record.start, record.split, record.end) == (0, 70, 100)
        window.stopping = True

    monkeypatch.setattr(experiment, "_run_live_acquisition", acquire)
    live.run_live_identification(
        experiment, board, dict(degree=1, inp_lag=1, out_lag=1, ext_lsq=False), None
    )
