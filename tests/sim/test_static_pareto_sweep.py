import numpy as np
import pytest
from fakes import Plant

from pydaq.system_identification import SystemIdentification


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_static_sweep_measures_both_branches_and_releases_output(
    board, arduino, nidaq, clock, tmp_path
):
    from pydaq.utils.live_identification import LiveHistory
    from pydaq.utils.static_identification import StaticSweepSettings

    device, pin = (arduino, 9) if board == "arduino" else (nidaq, 0)
    device.plant = Plant(0.54, 0.23, inputs=(pin,))
    obj = SystemIdentification(
        device="Arduino" if board == "arduino" else "Dev1", ts=0.04, save=False
    )
    obj.path = str(tmp_path)
    setup = StaticSweepSettings(
        low=1.0, high=4.0, points=5, min_hold=0.48, max_hold=1.8, return_sweep=True
    )
    sweep = setup.plan(obj.ts, arduino=board == "arduino")
    events = []
    with LiveHistory() as history:
        obj._run_live_acquisition(
            board, sweep, history, lambda session: events.append(history.count)
        )
        assert history.count > 60
    assert obj.identification_error is None
    assert sweep.done and len(sweep.points) == 9
    ascending = sweep.curve("ascending").samples
    descending = sweep.curve("descending").samples
    np.testing.assert_allclose(ascending, descending[::-1], atol=0.025)
    np.testing.assert_allclose(ascending[:, 1], 0.23 / 0.46 * ascending[:, 0], atol=0.025)
    assert events
    if board == "arduino":
        assert not arduino.is_open and arduino.sent[-1] == "9:0"
        assert len([msg for msg in arduino.sent if msg.startswith("Q:")]) == 9
    else:
        assert nidaq.written[-1] == 0 and all(not task.started for task in nidaq.tasks)


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_cancelled_static_sweep_does_not_publish_incomplete_curve(
    board, arduino, nidaq, clock, monkeypatch
):
    from pydaq.utils.live_identification import LiveHistory
    from pydaq.utils.static_identification import StaticSweepSettings

    device, pin = (arduino, 9) if board == "arduino" else (nidaq, 0)
    device.plant = Plant(0.54, 0.23, inputs=(pin,))
    obj = SystemIdentification(
        device="Arduino" if board == "arduino" else "Dev1", ts=0.04, save=False
    )
    sweep = StaticSweepSettings(points=5).plan(obj.ts, arduino=board == "arduino")
    observe = sweep.observe

    def cancel_after_first_plateau(*args):
        observe(*args)
        if sweep.ready:
            obj._session.request_stop()

    monkeypatch.setattr(sweep, "observe", cancel_after_first_plateau)
    with LiveHistory() as history:
        obj._run_live_acquisition(board, sweep, history, lambda session: None)
    assert obj.identification_error is None
    assert len(sweep.points) == 1 and sweep.phase == 0
    with pytest.raises(ValueError, match="incomplete"):
        sweep.curve("ascending")
    assert arduino.sent[-1] == "9:0" if board == "arduino" else nidaq.written[-1] == 0


def test_static_sweep_refuses_indistinct_pwm_levels_and_an_unsettled_plateau():
    from pydaq.utils.static_identification import StaticSweepSettings

    with pytest.raises(ValueError, match="distinct"):
        StaticSweepSettings(low=1.000, high=1.015, points=5).plan(0.04, arduino=True)
    sweep = StaticSweepSettings(points=5, min_hold=0.32, max_hold=0.6).plan(0.04, arduino=False)
    with pytest.raises(ValueError, match="did not settle"):
        for time in np.arange(0, 1.0, 0.04):
            sweep.observe(time, sweep.current, float(time))
    assert not sweep.points


def test_fixed_pareto_run_acquires_the_static_curve_before_the_dynamic_signal(
    arduino, clock, tmp_path, monkeypatch
):
    from pydaq.guis.multiobjective_identification import ParetoSetup
    from pydaq.utils.static_identification import StaticSweepSettings

    arduino.plant = Plant(0.54, 0.23, inputs=(9,))
    obj = SystemIdentification(
        device="Arduino",
        ts=0.04,
        prbs_bits=3,
        session_duration=5,
        start_save_time=0,
        inp_lag=1,
        out_lag=1,
        degree=1,
        ext_lsq=False,
        save=True,
    )
    obj.path = str(tmp_path)
    obj.pareto_setup = ParetoSetup(
        sweep=StaticSweepSettings(1.0, 4.0, points=5, min_hold=0.48, max_hold=1.8)
    )
    visited = []

    def opened(record, settings, previously_seen, *, setup):
        from pathlib import Path

        folder = Path(obj.path)
        assert folder.parent == tmp_path and folder.name.startswith("system_identification_")
        assert [f.name for f in folder.glob("*.json")] == ["timing.json"]
        assert setup.curve.source == "Measured" and not previously_seen
        assert (folder / "static_curve_ascending.dat").is_file()
        assert (folder / "input.dat").is_file()
        assert len(record.time) > len(setup.curve.samples)
        visited.append(setup)

    monkeypatch.setattr(obj, "_open_pareto", opened)
    obj.system_identification_arduino()
    assert obj.identification_error is None and visited
    assert not arduino.is_open


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_workbench_can_measure_a_static_curve_without_starting_identification(
    board, arduino, nidaq, clock, qtbot, tmp_path, monkeypatch
):
    from PySide6 import QtWidgets as W

    from pydaq.guis.multiobjective_identification import ParetoSetup
    from pydaq.pydaq_global import PYDAQ_Global_GUI
    from pydaq.utils.static_identification import StaticSweepSettings

    def unexpected(*args, **kwargs):
        pytest.fail("Standalone sweep started dynamic acquisition")

    monkeypatch.setattr(SystemIdentification, f"system_identification_{board}", unexpected)
    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    desk.family.setCurrentIndex(int(board == "nidaq"))
    desk.buttons.button(3).click()
    form = desk.form
    device, pin = (arduino, 9) if board == "arduino" else (nidaq, 0)
    device.plant = Plant(0.54, 0.23, inputs=(pin,))
    if board == "arduino":
        form.ao_channel_combo.setCurrentText("D9")
    form.Ts_in.setValue(0.04)
    form.path_line_edit.setText(str(tmp_path))
    form.yes_save_radio.setChecked(True)
    form.pareto_setup = ParetoSetup(
        sweep=StaticSweepSettings(
            1.0, 4.0, points=5, min_hold=0.48, max_hold=1.8, return_sweep=True
        )
    )
    form.multiobjective.setChecked(True)
    assert form.run_static_sweep.isEnabled()

    def choose_return_curve(dialog):
        combo = dialog.findChild(W.QComboBox)
        combo.setCurrentIndex(combo.findData("descending"))
        save = next(
            b for b in dialog.findChildren(W.QPushButton) if b.text().startswith("Save selected")
        )
        save.click()
        save.click()
        assert any("missing" in label.text() for label in dialog.findChildren(W.QLabel))
        save.click()
        return 0

    destinations = iter(["", str(tmp_path / "missing" / "return.dat"), str(tmp_path / "return")])
    monkeypatch.setattr(W.QDialog, "exec", choose_return_curve)
    monkeypatch.setattr(W.QFileDialog, "getSaveFileName", lambda *a: (next(destinations), ""))
    form.run_static_sweep.click()

    assert form.pareto_setup.curve.source == "Measured"
    folder = next(
        p for p in tmp_path.iterdir() if p.is_dir() and p.name.startswith("static_sweep_")
    )
    assert [f.name for f in folder.glob("*.json")] == ["timing.json"]
    assert (folder / "static_curve_ascending.dat").is_file()
    expected = np.loadtxt(folder / "static_curve_descending.dat")
    assert np.all(np.diff(expected[:, 0]) < 0)
    np.testing.assert_array_equal(np.loadtxt(tmp_path / "return.dat"), expected)
    np.testing.assert_array_equal(form.pareto_setup.curve.samples, expected)
    assert not (folder / "input.dat").exists()
    assert arduino.sent[-1] == "9:0" if board == "arduino" else nidaq.written[-1] == 0


def test_closed_sweep_keeps_raw_samples_but_cannot_seed_live_identification(
    tmp_path, monkeypatch, qapp
):
    import json
    from unittest.mock import Mock

    import shiboken6
    from PySide6 import QtWidgets as W

    from pydaq.guis.live_identification import run_live_identification
    from pydaq.guis.multiobjective_identification import ParetoSetup
    from pydaq.utils.static_identification import StaticSweepSettings

    model = SystemIdentification(device="Dev1", ts=0.04, save=True)
    model.path = str(tmp_path)
    model.pareto_setup = ParetoSetup(sweep=StaticSweepSettings(points=5))

    def cancel(board, sweep, history, update):
        session = Mock()
        history.append_chunk(np.arange(2) * 0.04, {"inp": np.ones(2), "out": np.zeros(2)})
        dialog = next(
            w
            for w in W.QApplication.topLevelWidgets()
            if shiboken6.isValid(w)
            and w.isVisible()
            and w.windowTitle().endswith("Static operating points")
        )
        dialog.reject()
        update(session)
        session.request_stop.assert_called_once()

    monkeypatch.setattr(model, "_run_live_acquisition", cancel)
    from pathlib import Path

    run_live_identification(model, "nidaq", {}, None)
    assert model.pareto_setup.curve is None
    first = Path(model.path)
    assert first.parent == tmp_path and first.name.startswith("system_identification_")
    assert [f.name for f in first.glob("*.json")] == ["timing.json"]
    report = json.loads((first / "timing.json").read_text())["static_sweep"]
    assert not report["complete"] and "cancelled" in report["reason"]
    np.testing.assert_allclose(
        np.loadtxt(first / "static_sweep.dat"), [[0.0, 1.0, 0.0], [0.04, 1.0, 0.0]]
    )
    assert not list(first.glob("static_curve*.dat"))

    run_live_identification(model, "nidaq", {}, None)
    second = Path(model.path)
    assert (
        second != first
        and second.parent == tmp_path
        and second.name.startswith("system_identification_")
    )
    np.testing.assert_allclose(
        np.loadtxt(second / "static_sweep.dat"), [[0.0, 1.0, 0.0], [0.04, 1.0, 0.0]]
    )
    assert [f.name for f in second.glob("*.json")] == ["timing.json"]


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_measure_static_curve_aligns_input_plot_causally_without_altering_saved_data(
    board, arduino, nidaq, clock, tmp_path, monkeypatch, qapp
):
    from pydaq.guis import multiobjective_identification as mod
    from pydaq.utils.static_identification import StaticSweepSettings

    device, pin = (arduino, 9) if board == "arduino" else (nidaq, 0)
    device.plant = Plant(0.54, 0.23, inputs=(pin,))
    obj = SystemIdentification(
        device="Arduino" if board == "arduino" else "Dev1", ts=0.04, save=True
    )
    obj.path = str(tmp_path)
    setup = mod.ParetoSetup(
        sweep=StaticSweepSettings(low=1.0, high=4.0, points=4, min_hold=0.48, max_hold=1.8)
    )

    captured = {}
    original_plot = mod.RealtimePlotWidget

    def capture_plot(*args, **kwargs):
        widget = original_plot(*args, **kwargs)
        captured["plot"] = widget
        return widget

    now = [0.0]
    monkeypatch.setattr(mod, "RealtimePlotWidget", capture_plot)
    monkeypatch.setattr(mod, "monotonic", lambda: now[0])

    original_run = obj._run_live_acquisition

    def run_and_flush(target_board, sweep, history, update):
        original_run(target_board, sweep, history, update)
        # Perform one deterministic plot update after the worker thread has stopped.
        now[0] = 1.0
        update(obj._session)
        plot = captured["plot"]
        captured["step_mode"] = plot.curve("inp").opts["stepMode"]
        captured["inp"] = tuple(np.array(arr, copy=True) for arr in plot.curve("inp").getData())
        captured["out"] = tuple(np.array(arr, copy=True) for arr in plot.curve("out").getData())

    monkeypatch.setattr(obj, "_run_live_acquisition", run_and_flush)

    result = mod.measure_static_curve(obj, board, setup, standalone=False)
    qapp.processEvents()
    assert result is not None and result.curve is not None

    from pathlib import Path

    saved = np.loadtxt(Path(obj.path) / "static_sweep.dat")
    saved_t, saved_inp, saved_out = saved[:, 0], saved[:, 1], saved[:, 2]
    assert len(saved_t) > 20
    # Saved timestamps remain exact read timestamps with regular period.
    np.testing.assert_allclose(np.diff(saved_t), obj.ts, atol=1e-3)

    assert captured["step_mode"] == "right"
    x_inp, y_inp = captured["inp"]
    x_out, y_out = captured["out"]

    # Output trace is never shifted.
    assert len(x_out) > 0
    np.testing.assert_allclose(x_out, saved_t[: len(x_out)])
    np.testing.assert_allclose(y_out, saved_out[: len(y_out)])

    # Every plotted input step edge is drawn at the read sample preceding the write.
    transitions = np.flatnonzero(np.diff(saved_inp[: len(x_out)]) != 0) + 1
    assert len(transitions) >= 1
    first_step = transitions[0]
    new_level = saved_inp[first_step]
    plotted_edges = np.flatnonzero(np.isclose(y_inp, new_level))
    assert len(plotted_edges) >= 1
    assert x_inp[plotted_edges[0]] == pytest.approx(saved_t[first_step - 1])


def test_standalone_static_curve_plots_points_only_without_connecting_lines(
    arduino, clock, tmp_path, monkeypatch, qapp
):
    from pydaq.guis import multiobjective_identification as mod
    from pydaq.utils.static_identification import StaticSweepSettings

    arduino.plant = Plant(0.54, 0.23, inputs=(9,))
    obj = SystemIdentification(device="Arduino", ts=0.04, save=False)
    obj.path = str(tmp_path)
    setup = mod.ParetoSetup(
        None,
        "merr",
        10,
        False,
        5,
        StaticSweepSettings(points=4, min_hold=0.2, max_hold=2.0, return_sweep=True),
    )

    plots = []
    original_cls = mod.RealtimePlotWidget

    def capture_plot(*args, **kwargs):
        widget = original_cls(*args, **kwargs)
        plots.append(widget)
        return widget

    monkeypatch.setattr(mod, "RealtimePlotWidget", capture_plot)
    result = mod.measure_static_curve(obj, "arduino", setup, standalone=True)
    assert result is not None
    measured_plot = plots[-1]
    for name in ("ascending", "descending"):
        item = measured_plot.curve(name)
        assert item.opts["pen"] is None
        assert item.opts["symbol"] in ("o", "s")


def test_pareto_dialog_allows_typing_large_offline_and_live_weights(qtbot):
    from pydaq.guis.multiobjective_identification import ParetoConfigDialog

    dialog = ParetoConfigDialog(None, allow_sweep=True)
    qtbot.addWidget(dialog)
    assert dialog.count.maximum() >= 1000
    assert dialog.preview_count.maximum() >= 1000
    dialog.count.setValue(120)
    dialog.preview_count.setValue(40)
    assert dialog.count.value() == 120
    assert dialog.preview_count.value() == 40
