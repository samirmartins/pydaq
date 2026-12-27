"""TDD tests for PYDAQ's pyqtgraph-based real-time plotting foundation."""

from __future__ import annotations

import os
import subprocess
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest
from PySide6 import QtCore, QtGui, QtWidgets

from pydaq.guis.realtime_plot import (
    DEFAULT_PALETTE,
    RealtimePlotWidget,
    RealtimePlotWindow,
    _TrackedMainWindow,
)


def test_widget_creates_panels_and_curves_with_downsampling(qtbot):
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)
    with pytest.raises(TypeError):
        RealtimePlotWidget(theme="dark")

    plot_item = widget.add_panel(
        "main", ylabel="Voltage (V)", xlabel="Time (s)", title="Acquisition"
    )
    curve = widget.add_curve("main", "A0", label="Channel A0")

    assert widget.panel("main") is plot_item
    assert widget.curve("A0") is curve
    assert curve.opts["clipToView"] is True
    assert curve.opts["autoDownsample"] is True
    assert curve.opts["downsampleMethod"] == "peak"
    assert len(DEFAULT_PALETTE) >= 8


def test_widget_updates_curves_in_place_without_clearing_and_handles_empty_or_mismatched(qtbot):
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)

    widget.add_panel("main", ylabel="Voltage (V)", xlabel="Time (s)")
    curve = widget.add_curve("main", "ch0", label="ai0", dashed=True, step_mode=False)

    # Empty data must not crash
    widget.update_curve("ch0", [], [])
    x_out, y_out = curve.getData()
    assert x_out is None or len(x_out) == 0

    # Normal update reuses exact same PlotDataItem instance
    x = np.linspace(0.0, 1.0, 100)
    y = np.sin(2 * np.pi * x)
    widget.update_curve("ch0", x, y)
    assert widget.curve("ch0") is curve
    x_out, y_out = curve.getData()
    assert len(x_out) == 100
    assert np.allclose(y_out, y)

    # Mismatched lengths are safely truncated to min(len(x), len(y))
    widget.update_curve("ch0", x[:20], y[:15])
    x_out, y_out = curve.getData()
    assert len(x_out) == 15 and len(y_out) == 15

    # Visibility toggle & clear_data preserve curve registration
    widget.set_curve_visible("ch0", False)
    assert not curve.isVisible()
    widget.set_curve_visible("ch0", True)
    assert curve.isVisible()

    widget.clear_data()
    assert widget.curve("ch0") is curve
    x_out, y_out = curve.getData()
    assert x_out is None or len(x_out) == 0


def test_widget_secondary_pwm_axis_scales_and_links_cleanly(qtbot):
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)

    widget.add_panel(
        "u",
        ylabel="Control Effort (V)",
        xlabel="Time (s)",
        secondary_ylabel="PWM Duty Cycle",
        secondary_scale=51.0,
    )
    widget.add_curve("u", "u0", label="D9")
    widget.update_curve("u0", [0.0, 1.0, 2.0], [0.0, 2.5, 5.0])

    assert "u" in widget._secondary_views
    secondary_vb = widget._secondary_views["u"]
    _, (y_min_sec, y_max_sec) = secondary_vb.viewRange()
    _, (y_min_pri, y_max_pri) = widget.panel("u").vb.viewRange()
    assert np.isclose(y_min_sec, y_min_pri * 51.0, rtol=1e-3, atol=1e-3)
    assert np.isclose(y_max_sec, y_max_pri * 51.0, rtol=1e-3, atol=1e-3)


def test_widget_linked_lqr_panels_and_unknown_panel_raises(qtbot):
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)

    widget.add_panel("y", ylabel="Outputs (y)")
    widget.add_panel("u", ylabel="Control (u)", xlabel="Time (s)", link_x_to="y")
    widget.add_curve("y", "y1", label="y1")
    widget.add_curve("u", "u1", label="u1")

    assert widget.panel("u").vb.linkedView(0) is widget.panel("y").vb

    with pytest.raises(KeyError):
        widget.add_curve("nonexistent", "c1")


def test_window_emits_closed_signal_on_close(qtbot):
    win = RealtimePlotWindow(title="PYDAQ Test Window")
    qtbot.addWidget(win)
    win.configure_standard(ylabel="Voltage (V)", xlabel="Time (s)")

    closed_events = []
    win.closed.connect(lambda: closed_events.append(True))
    win.show()
    win.close()

    assert closed_events == [True]


def test_window_dynamic_multichannel_and_filtered_update(qtbot):
    win = RealtimePlotWindow(title="DataAcquisition Realtime")
    qtbot.addWidget(win)
    win.configure_standard(ylabel="Voltage (V)", xlabel="Time (s)")

    t = np.linspace(0, 1.0, 50)
    x_dict = {"A0": t, "A1": t}
    y1_dict = {"A0": np.sin(t), "A1": np.cos(t)}
    y2_dict = {"A0": np.sin(t) * 0.9, "A1": np.cos(t) * 0.9}

    win.update_channel_series(x_dict, y1_dict, y2_values=y2_dict)
    first_curve = win.plot_widget.curve("y1:A0")
    assert "y1:A0" in win.plot_widget._curves
    assert "y1:A1" in win.plot_widget._curves
    assert "y2:A0" in win.plot_widget._curves
    assert "y2:A1" in win.plot_widget._curves

    # Second update must reuse the exact same curve objects (no clear/recreate)
    win.update_channel_series(x_dict, y1_dict, y2_values=y2_dict)
    assert win.plot_widget.curve("y1:A0") is first_curve


def test_window_lqr_layout_respects_active_panels(qtbot):
    win = RealtimePlotWindow(title="LQR Realtime")
    qtbot.addWidget(win)
    win.configure_lqr(active_plots=("y", "u"), show_pwm_axis=True)

    assert list(win.plot_widget._panels.keys()) == ["y", "u"]
    assert "u" in win.plot_widget._secondary_views

    t = [0.0, 0.1, 0.2]
    win.update_lqr(
        time_values=t,
        y_values={"y1": [0.0, 0.5, 1.0]},
        x_state_values={"x1": [0.0, 0.5, 1.0]},
        e_values={"e1": [1.0, 0.5, 0.0]},
        u_values={"u1": [2.0, 1.5, 1.0]},
    )
    x_out, y_out = win.plot_widget.curve("y:y1").getData()
    assert len(x_out) == 3 and np.allclose(y_out, [0.0, 0.5, 1.0])


def test_drawing_100k_noisy_points_is_fast(qtbot):
    """Time a complete frame, including painting both dense curves."""
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)
    widget.resize(1000, 600)
    widget.add_panel("main")
    widget.add_curve("main", "original")
    widget.add_curve("main", "filtered", dashed=True)
    widget.show()
    x = np.arange(100_000) * 1e-4
    y = np.sin(9 * x) + np.random.default_rng(0).normal(0, 0.1, x.size)

    frames = []
    for k in range(7):
        start = time.perf_counter()
        widget.update_curve("original", x, y + k * 1e-3)
        widget.update_curve("filtered", x, y - k * 1e-3)
        QtWidgets.QApplication.processEvents()
        widget.viewport().repaint()
        frames.append(time.perf_counter() - start)
    assert np.median(frames) < 0.06


def test_short_peaks_stay_visible_with_many_points(qtbot):
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)
    widget.resize(1000, 600)
    widget.add_panel("main")
    widget.add_curve("main", "signal")
    widget.show()
    y = np.zeros(100_000)
    y[54_321], y[77_777] = 5, -5  # one sample each
    widget.update_curve("signal", np.arange(y.size) * 1e-4, y)
    QtWidgets.QApplication.processEvents()
    _, drawn = widget.curve("signal").getData()
    assert drawn.size < 5000 and drawn.max() == 5 and drawn.min() == -5


def test_control_dialogs_use_realtime_plot_widget(qtbot):
    """PID and DDC real-time dialogs must embed RealtimePlotWidget with zero Matplotlib canvas."""
    from pydaq.guis.data_driven_control_nidaq_window_dialog import (
        Data_Driven_Control_NIDAQ_Window_Dialog,
    )
    from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    pid_dlg = PID_Control_Window_Dialog()
    qtbot.addWidget(pid_dlg)
    assert isinstance(pid_dlg.plot_widget, RealtimePlotWidget)
    pid_dlg.unit = "Temperature (C)"
    pid_dlg.init_plot()
    for t, output in ((0.0, 0.0), (0.1, 1.0), (0.2, 2.0)):
        pid_dlg.buffer.append_sample(
            t, {"output": output, "error": 2.0 - output, "setpoint": 2.0, "control": 0.0}
        )
    pid_dlg._update_plot_gui_safe()
    assert len(pid_dlg.plot_widget.curve("output").getData()[0]) == 3

    ddc_ard = Data_Driven_Control_Window_Dialog()
    qtbot.addWidget(ddc_ard)
    assert isinstance(ddc_ard.plot_prbs, RealtimePlotWidget)
    assert isinstance(ddc_ard.plot_ctl, RealtimePlotWidget)
    ddc_ard.prbs_buffer.append_chunk(
        [0.0, 0.1], {"requested": [0.0, 5.0], "u": [0.0, 5.0], "y": [0.0, 2.5]}
    )
    ddc_ard._dirty = True
    ddc_ard._draw()
    assert len(ddc_ard.plot_prbs.curve("u").getData()[0]) == 2
    ddc_ard.timer.stop()

    ddc_ni = Data_Driven_Control_NIDAQ_Window_Dialog()
    qtbot.addWidget(ddc_ni)
    assert isinstance(ddc_ni.plot_prbs, RealtimePlotWidget)
    assert isinstance(ddc_ni.plot_ctl, RealtimePlotWidget)
    ddc_ni.control_buffer.append_chunk(
        [0.0, 0.1], {"r": [1.0, 1.0], "y": [0.5, 0.9], "u": [2.0, 1.2]}
    )
    ddc_ni._dirty = True
    ddc_ni.draw()
    assert len(ddc_ni.plot_ctl.curve("y").getData()[0]) == 2
    ddc_ni.timer.stop()


@pytest.fixture
def jupyter(monkeypatch):
    """Simulate a Jupyter kernel and collect what is displayed in the cell."""
    displayed = []
    shell = type("ZMQInteractiveShell", (), {})()
    ipython, display = types.ModuleType("IPython"), types.ModuleType("IPython.display")
    ipython.get_ipython = lambda: shell
    display.Image = lambda data: data
    display.display = displayed.append
    monkeypatch.setitem(sys.modules, "IPython", ipython)
    monkeypatch.setitem(sys.modules, "IPython.display", display)
    return displayed


@pytest.mark.parametrize("window", [RealtimePlotWindow, _TrackedMainWindow])
def test_jupyter_shows_the_plot_in_the_cell(qapp, jupyter, window):
    win, closed_by_user = window(), []
    win.closed.connect(lambda: closed_by_user.append(True))
    win.show_blocking()
    assert len(jupyter) == 1 and jupyter[0].startswith(b"\x89PNG")
    assert win._is_closed and not closed_by_user


def test_gui_opened_from_jupyter_keeps_its_windows(qapp, jupyter, monkeypatch):
    monkeypatch.setattr(qapp, "_pydaq_window", True, raising=False)
    win = RealtimePlotWindow()
    win.show_blocking()
    assert not jupyter and not win._is_closed


def test_pyqtgraph_uses_pyside6_when_pyqt6_is_also_installed(tmp_path):
    (tmp_path / "PyQt6").mkdir()
    for name in ("__init__", "QtCore"):
        (tmp_path / "PyQt6" / f"{name}.py").touch()
    root = str(Path(__file__).resolve().parents[2])
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(tmp_path), root, os.environ.get("PYTHONPATH", "")]),
    }
    code = "from pydaq.guis.realtime_plot import pg; print(pg.Qt.QT_LIB)"
    process = subprocess.Popen(
        [sys.executable, "-c", code], env=env, stdout=subprocess.PIPE, text=True
    )
    assert process.communicate(timeout=25)[0].strip() == "PySide6"


def test_workbench_plot_keeps_legend_outside_data(qtbot, monkeypatch):
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)
    panel = widget.add_panel("y", ylabel="Voltage (V)", xlabel="Time (s)")
    signal = widget.add_curve("y", "output", label="A0")
    target = widget.add_curve("y", "ref", label="Reference", dashed=True)
    widget.resize(800, 500)
    widget.show()
    widget.update_curve("output", [0, 1], [1, 2])
    assert widget.curve("output") is signal
    assert signal.opts["pen"].color().name() == "#005452"
    assert target.opts["pen"].color().name() == "#973909"
    for line in (signal, target):
        assert line.opts["pen"].widthF() >= 2.5
    for side in ("bottom", "left"):
        assert panel.getAxis(side).zValue() < panel.vb.zValue()
    assert panel.getAxis("left").labelText == "Voltage (V)"
    assert panel.legend.sceneBoundingRect().bottom() <= panel.vb.sceneBoundingRect().top()
    assert len(panel.legend.items) == 2


def test_workbench_validation_plots_and_live_controllers(qtbot, monkeypatch):
    from pydaq.guis import realtime_plot as plots
    from pydaq.guis.data_driven_control_nidaq_window_dialog import (
        Data_Driven_Control_NIDAQ_Window_Dialog,
    )
    from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    for cls in (
        PID_Control_Window_Dialog,
        Data_Driven_Control_Window_Dialog,
        Data_Driven_Control_NIDAQ_Window_Dialog,
    ):
        dialog = cls()
        qtbot.addWidget(dialog)
        charts = dialog.findChildren(RealtimePlotWidget)
        assert charts and all(
            chart.backgroundBrush().color().name() == "#f1f5f8" for chart in charts
        )
        dialog.close()
    monkeypatch.setattr(plots._TrackedMainWindow, "show_blocking", lambda self: None)
    values = np.arange(8)
    win = plots.show_model_results_window(values, values, [values], [values], ["ERR"], [0])
    qtbot.addWidget(win)
    for row, column in ((1, 0), (2, 0), (2, 1)):
        panel = win.plot_layout.getItem(row, column)
        assert panel.getAxis("left").zValue() < panel.vb.zValue()
        for series in panel.listDataItems():
            assert series.opts["pen"].widthF() >= 2.5
    assert win.plot_layout.getItem(2, 0).getAxis("bottom").labelText == "Lag"


def test_dense_trace_recovers_full_weight_on_zoom_and_smooth_data(qtbot):
    plot = RealtimePlotWidget()
    qtbot.addWidget(plot)
    plot.resize(1000, 600)
    panel = plot.add_panel("input")
    series = plot.add_curve("input", "u", dashed=True)
    plot.show()
    x = np.arange(100_000)
    for values, dense in [(np.sin(x / 5000), False), (x % 2, True)]:
        plot.update_curve("u", x, values)
        QtWidgets.QApplication.processEvents()
        pen = series.curve.opts["pen"]
        assert pen.widthF() == (1 if dense else 2.5)
        assert pen.style() == series.opts["pen"].style()
    panel.setXRange(0, 12, padding=0)
    QtWidgets.QApplication.processEvents()
    assert series.curve.opts["pen"].widthF() == 2.5


def test_short_panels_keep_y_ticks_readable_and_aligned(qtbot):
    window = RealtimePlotWindow(size=(1000, 600))
    qtbot.addWidget(window)
    t = np.linspace(0, 1000, 5000)
    for index in range(4):
        name = f"p{index}"
        window.plot_widget.add_panel(
            name, ylabel="Voltage (V)", xlabel="Time (s)", link_x_to="p0" if index else None
        )
        window.plot_widget.add_curve(name, name)
        window.plot_widget.curve(name).setData(t, 4.5 * np.sin(t * (index + 1)))
    window.show()
    qtbot.waitExposed(window)
    qtbot.waitUntil(lambda: window.plot_widget.panel("p3").vb.viewRange()[1][1] > 4)
    widths = set()
    image = QtGui.QImage(10, 10, QtGui.QImage.Format_ARGB32)
    for index in range(4):
        axis = window.plot_widget.panel(f"p{index}").getAxis("left")
        painter = QtGui.QPainter(image)
        specs = axis.generateDrawSpecs(painter)[2]
        painter.end()
        labels = sorted(rect.center().y() for rect, _, _ in specs)
        low, high = axis.range
        for rect, _, text in specs:  # each number sits at its own value
            value = (
                high - (rect.center().y() - axis.geometry().top()) * (high - low) / axis.height()
            )
            assert abs(float(text) - value) < (high - low) / axis.height() * 3, (text, value)
        assert len(labels) >= 2, (index, axis.height())
        assert min(b - a for a, b in zip(labels, labels[1:])) >= 18, (index, labels)
        widths.add(axis.width())
    assert len(widths) == 1


def live_window(qtbot, live=True):
    win = RealtimePlotWindow(live=live)
    qtbot.addWidget(win)
    win.configure_standard()
    win.plot_widget.add_curve("main", "A0")
    return win, {a.text(): a for a in win.findChild(QtWidgets.QToolBar).actions()}


def test_live_window_follows_the_last_seconds(qtbot):
    win, actions = live_window(qtbot)
    panel = win.plot_widget.panel("main")
    x = np.arange(0, 60, 0.1)
    actions["Last 10 s"].trigger()
    win.plot_widget.update_curve("A0", x, np.sin(x))
    np.testing.assert_allclose(panel.vb.viewRange()[0], [x[-1] - 10, x[-1]])
    actions["Last 30 s"].trigger()
    np.testing.assert_allclose(panel.vb.viewRange()[0], [x[-1] - 30, x[-1]])
    actions["Full"].trigger()
    assert panel.vb.state["autoRange"][0]
    panel.setXRange(1, 2)
    actions["Reset view"].trigger()
    assert all(panel.vb.state["autoRange"])


def test_plain_window_offers_only_the_view_tools(qtbot):
    win, actions = live_window(qtbot, live=False)
    assert {"Reset view", "Crosshair", "Save PNG…"} <= set(actions)
    assert "Last 10 s" not in actions and not win.statusBar().isVisible()


def test_window_saves_the_plot_as_png(qtbot, monkeypatch, tmp_path):
    win, actions = live_window(qtbot)
    target = tmp_path / "plot.png"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    actions["Save PNG…"].trigger()
    assert QtGui.QImage(str(target)).width() > 0


def test_crosshair_reads_the_point_under_the_cursor(qtbot):
    win, actions = live_window(qtbot)
    win.show()
    x = np.arange(0, 10, 0.1)
    win.plot_widget.update_curve("A0", x, x)
    qtbot.waitExposed(win)
    QtWidgets.QApplication.processEvents()
    panel = win.plot_widget.panel("main")
    win._move_crosshair(panel.sceneBoundingRect().center())
    assert not win.readout.text()
    actions["Crosshair"].trigger()
    win._move_crosshair(QtCore.QPointF(-10.0, -10.0))
    assert not win.readout.text()
    win.plot_widget.scene().sigMouseMoved.emit(panel.vb.mapViewToScene(QtCore.QPointF(5, 2.5)))
    assert "x 5" in win.readout.text() and "y 2.5" in win.readout.text()
    actions["Crosshair"].trigger()
    assert win.readout.text() == ""


def test_live_status_counts_samples_period_and_gaps(qtbot):
    win, _ = live_window(qtbot)
    x = np.delete(np.arange(0, 60, 0.1), range(100, 105))
    win.plot_widget.update_curve("A0", x, np.zeros_like(x))
    assert win.stats.text() == "Samples 595  ·  Period 100 ms  ·  Gaps 1"
    win.plot_slice = slice(1, 20000, 2)
    x = np.arange(20000)[win.plot_slice] * 0.00002
    win.plot_widget.update_curve("A0", x, x)
    win._show_stats()
    assert win.stats.text() == "Samples 20000  ·  Period 0.02 ms  ·  Display 1/2"


def test_model_results_window_holds_the_model_err_and_report(qtbot, monkeypatch, tmp_path, errors):
    from pydaq.guis import realtime_plot as plots

    monkeypatch.setattr(plots._TrackedMainWindow, "show_blocking", lambda self: None)
    values = np.arange(8)
    exports = []

    def save_model(path):
        exports.append(Path(path))
        if Path(path).stem == "blocked":
            raise OSError("destination unavailable")

    long_fraction = "<table><tr><td>" + "0.12345678s⁸+" * 40 + "</td></tr></table>"
    transfers = {
        "H(z)": {
            "latex": r"$H(z)=\frac{0.3}{z-0.5}$",
            "html": "<b>H(z)</b>",
            "note": "Incremental transfer function",
        },
        "H(s)": {
            "latex": r"$H(s)=\frac{4-0.2s}{s+6.666666667}$",
            "html": long_fraction,
            "note": "Bilinear equivalent (Tustin) · Tₛ = 0.1 s (Arduino board timer)",
        },
    }
    panel = dict(
        html_blocks=["<i>y</i>"],
        equation_texts=["Mathematical Model", "$y_k = 0.5 y_{k-1}$"],
        err_rows=[["Regressors", "Parameters", "ERR"], ["y(k-1)", "0.5", "0.9"]],
        warning="Recording incomplete: 5 of 10 samples.",
        save_model=save_model,
        transfers=transfers,
    )
    win = plots.show_model_results_window(
        values, values, [values], [values], ["RRSE"], ["0.1"], model_panel=panel
    )
    qtbot.addWidget(win)
    assert win.err_table.rowCount() == 1 and win.err_table.item(0, 2).text() == "0.9"
    assert "5 of 10" in win.warning.text()
    tabs = win.findChild(QtWidgets.QTabWidget)
    assert tabs is not None
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["ARX equation", "H(z)", "H(s)"]
    assert tabs.currentIndex() == 0
    win.resize(960, 590)
    win.show()
    tabs.setCurrentIndex(2)
    QtWidgets.QApplication.processEvents()
    assert win.width() == 960
    assert win.err_table.isVisible() and win.metrics_table.isVisible()
    assert tabs.currentWidget().horizontalScrollBar().maximum() > 0
    assert any(
        "Tₛ = 0.1 s" in label.text()
        for label in tabs.currentWidget().findChildren(QtWidgets.QLabel)
    )
    buttons = {b.text(): b for b in win.findChildren(QtWidgets.QPushButton)}
    buttons["Copy LaTeX"].click()
    copied = QtWidgets.QApplication.clipboard().text().splitlines()
    assert copied == [
        "y_k = 0.5 y_{k-1}",
        *(section["latex"].strip("$") for section in transfers.values()),
    ]
    target = tmp_path / "report.md"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    buttons["Export report…"].click()
    report = target.read_text(encoding="utf-8")
    assert all(
        text in report
        for text in ("$y_k = 0.5 y_{k-1}$", "| y(k-1) | 0.5 | 0.9 |", "| RRSE | 0.1 |", "5 of 10")
    )
    for domain, section in transfers.items():
        assert f"### {domain}\n\n{section['latex']}\n\n{section['note']}" in report

    choices = iter([None, "blocked", "fitted model"])

    def choose_model_path(dialog):
        assert dialog.acceptMode() == QtWidgets.QFileDialog.AcceptMode.AcceptSave
        assert not dialog.testOption(QtWidgets.QFileDialog.Option.DontConfirmOverwrite)
        assert dialog.defaultSuffix() == "syspy"
        assert Path(dialog.selectedFiles()[0]).name == "model.syspy"
        choice = next(choices)
        if choice is None:
            return QtWidgets.QDialog.DialogCode.Rejected
        # Avoid desktop-portal native dialogs ignoring programmatic selectFile() under offscreen Qt.
        dialog.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog, True)
        dialog.selectFile(str(tmp_path / choice))
        return QtWidgets.QDialog.DialogCode.Accepted

    monkeypatch.setattr(QtWidgets.QFileDialog, "exec", choose_model_path)
    save = buttons["Save model…"]
    save.click()
    assert not exports and not errors
    save.click()
    assert "destination unavailable" in errors[-1]
    assert save.isEnabled()
    save.click()
    assert exports == [tmp_path / "blocked.syspy", tmp_path / "fitted model.syspy"]


def test_results_without_an_arx_model_have_no_transfer_tabs(qtbot, monkeypatch):
    from pydaq.guis import realtime_plot as plots

    monkeypatch.setattr(plots._TrackedMainWindow, "show_blocking", lambda self: None)
    values = np.arange(8)
    panel = dict(
        html_blocks=["<i>Nonlinear model</i>"],
        equation_texts=["Mathematical Model", "$y_k = x_{k-1}^2$"],
        err_rows=[["Regressors", "Parameters", "ERR"], ["x(k-1)^2", "1", "1"]],
        transfers={},
    )
    win = plots.show_model_results_window(
        values, values, [values], [values], ["RRSE"], ["0"], model_panel=panel
    )
    qtbot.addWidget(win)
    assert win.findChild(QtWidgets.QTabWidget) is None
    assert any("Nonlinear model" in label.text() for label in win.findChildren(QtWidgets.QLabel))


def test_model_results_prioritize_held_out_validation(qtbot, monkeypatch, tmp_path):
    from pydaq.guis import realtime_plot as plots

    monkeypatch.setattr(plots._TrackedMainWindow, "show_blocking", lambda self: None)
    values = np.arange(8)
    panel = dict(
        html_blocks=["Model equation"],
        equation_texts=["Model", "$y_k = x_{k-1}$"],
        err_rows=[["Regressors", "Parameters", "ERR"], ["x(k-1)", "1", "1"]],
        validation=dict(model="FROLS · AIC · Polynomial", training=24, validation=8, rrse=0.025),
    )
    window = plots.show_model_results_window(
        values, values, [values], [values], ["RRSE"], ["0.025"], model_panel=panel
    )
    qtbot.addWidget(window)
    assert all(
        text in window.validation_summary.text() for text in ("FROLS · AIC", "24", "8", "0.025")
    )
    assert [item.name() for item in window.validation_plot.listDataItems()] == [
        "Measured",
        "Predicted",
    ]
    assert window.validation_summary.parent().layout().indexOf(window.validation_summary) < 2
    target = tmp_path / "summary.md"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    next(
        button
        for button in window.findChildren(QtWidgets.QPushButton)
        if button.text() == "Export report…"
    ).click()
    assert "FROLS · AIC · Polynomial" in target.read_text(encoding="utf-8")


def test_automatic_colors_skip_the_ones_already_in_the_panel(qtbot):
    """Original A1 took the same color as Original A0, given explicitly (Get Data with a filter)."""
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)
    widget.add_panel("main")
    curves = [
        widget.add_curve("main", "a0", color="#4EA8DE"),
        widget.add_curve("main", "f0", color="#E71D36"),
        widget.add_curve("main", "a1"),
        widget.add_curve("main", "f1"),
    ]
    colors = [c.opts["pen"].color().name() for c in curves]
    assert len(set(colors)) == 4


def test_time_axis_never_shows_a_scale_factor(qtbot):
    """Under 1 s the axis read 'Time (s) (x0.001)': the label already gives the unit."""
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)
    widget.add_panel(
        "main",
        ylabel="Voltage (V)",
        xlabel="Time (s)",
        secondary_ylabel="PWM",
        secondary_scale=51.0,
    )
    widget.add_curve("main", "c")
    widget.update_curve("c", np.linspace(0, 0.9, 10), np.linspace(0, 0.005, 10))
    plot = widget.panel("main")
    assert not any(plot.getAxis(name).autoSIPrefix for name in ("left", "bottom", "right"))


def test_secondary_axis_draws_no_grid_over_the_primary_one(qtbot):
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)
    widget.add_panel("u", ylabel="Control (V)", secondary_ylabel="PWM", secondary_scale=51.0)
    assert widget.panel("u").getAxis("right").grid is False


def test_pid_label_replaces_the_placeholder_then_reuses_the_equation(qtbot):
    from pydaq.guis.realtime_plot import show_pid_equation_label

    parent = QtWidgets.QWidget()
    qtbot.addWidget(parent)
    layout = QtWidgets.QVBoxLayout(parent)
    placeholder = QtWidgets.QWidget()
    layout.addWidget(placeholder)
    assert show_pid_equation_label(layout, None, None, None) is None
    assert layout.itemAt(0).widget() is placeholder
    label = show_pid_equation_label(layout, None, 2.0, None)
    assert placeholder.parent() is None
    assert "2.00" in label.text() and "&int;" in label.text()
    assert show_pid_equation_label(layout, 1.0, None, 0.5) is label
    assert layout.count() == 1 and "&int;" not in label.text() and "0.50" in label.text()


def test_channel_update_truncates_samples_without_timestamps_and_skips_empty_filters(qtbot):
    win = RealtimePlotWindow()
    qtbot.addWidget(win)
    win.update_channel_series([0.0, 0.01], {"A0": [1.0, 2.0, 3.0]}, {"A0": []})
    x, y = win.plot_widget.curve("y1:A0").getOriginalDataset()
    np.testing.assert_array_equal(x, [0.0, 0.01])
    np.testing.assert_array_equal(y, [1.0, 2.0])
    assert "y2:A0" not in win.plot_widget._curves


def test_standalone_window_waits_for_close_only_outside_workbench(qtbot, monkeypatch, qapp):
    from pydaq.guis import realtime_plot

    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.setattr(realtime_plot, "_is_jupyter_notebook", lambda: False)
    monkeypatch.setattr(qapp, "_pydaq_window", object(), raising=False)
    win = _TrackedMainWindow()
    qtbot.addWidget(win)
    events = []

    def close_loop(loop):
        win.close()
        events.append("closed")

    monkeypatch.setattr(QtCore.QEventLoop, "exec", close_loop)
    win.show_blocking()
    assert win.isVisible() and not events
    qapp._pydaq_window = None
    with qtbot.waitSignal(win.closed):
        win.show_blocking()
    assert events == ["closed"] and not win.isVisible()


def test_pwm_axis_tracks_voltage_zoom_and_only_labels_valid_codes(qtbot):
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)
    panel = widget.add_panel("input", ylabel="Voltage (V)")
    widget.add_pwm_axis("input")
    axis = panel.getAxis("right")
    assert axis.linkedView() is panel.vb
    for low, high, endpoints in [(-0.5, 5.5, (0, 255)), (2.48, 2.52, (127, 128))]:
        panel.setYRange(low, high, padding=0)
        assert axis.range == pytest.approx([low, high])
        spacing, volts = axis.tickValues(*axis.range, 300)[0]
        codes = list(map(int, axis.tickStrings(volts, axis.scale, spacing)))
        assert (codes[0], codes[-1]) == endpoints
        assert volts == pytest.approx(np.array(codes) * 5 / 255)


def test_show_window_blocking_ignores_deleted_or_closed_window(qtbot):
    import shiboken6

    from pydaq.guis.realtime_plot import RealtimePlotWindow, _show_window_blocking

    win = RealtimePlotWindow(title="Closed before blocking")
    shiboken6.delete(win)
    # Must not raise RuntimeError even if WA_DeleteOnClose already deleted the C++ object.
    _show_window_blocking(win)


def test_pwm_axis_reserves_width_to_prevent_tick_label_overlap(qtbot):
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)
    panel = widget.add_panel("main", ylabel="Voltage (V)")
    widget.add_pwm_axis("main")
    axis = panel.getAxis("right")
    assert axis.fixedWidth is not None and axis.fixedWidth >= 60
