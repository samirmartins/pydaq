"""TDD tests for PYDAQ's pyqtgraph-based real-time plotting foundation."""

from __future__ import annotations

import time
import numpy as np
import pytest

from pydaq.guis.realtime_plot import (
    DEFAULT_PALETTE,
    RealtimePlotWidget,
    RealtimePlotWindow,
)


def test_widget_creates_panels_and_curves_with_downsampling(qtbot):
    widget = RealtimePlotWidget(theme="dark")
    qtbot.addWidget(widget)

    plot_item = widget.add_panel("main", ylabel="Voltage (V)", xlabel="Time (s)", title="Acquisition")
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
    win = RealtimePlotWindow(title="GetData Realtime")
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


def test_performance_50k_points_update_is_fast(qtbot):
    """Updating 50,000 samples in place must complete well under 150 ms even offscreen."""
    widget = RealtimePlotWidget()
    qtbot.addWidget(widget)
    widget.add_panel("main", ylabel="Voltage (V)", xlabel="Time (s)")
    widget.add_curve("main", "ch0", label="ai0")

    x = np.linspace(0.0, 5.0, 50_000, dtype=np.float64)
    y = np.sin(2 * np.pi * 10.0 * x)

    # Warm up once, then time 10 consecutive updates
    widget.update_curve("ch0", x, y)
    t0 = time.perf_counter()
    for _ in range(10):
        widget.update_curve("ch0", x, y)
    avg_ms = (time.perf_counter() - t0) * 1000.0 / 10.0

    assert avg_ms < 150.0, f"50k-point curve update took {avg_ms:.2f} ms (expected < 150 ms)"


def test_control_dialogs_use_realtime_plot_widget(qtbot):
    """PID and DDC real-time dialogs must embed RealtimePlotWidget with zero Matplotlib canvas."""
    from pydaq.guis.data_driven_control_nidaq_window_dialog import Data_Driven_Control_NIDAQ_Window_Dialog
    from pydaq.guis.data_driven_control_window_dialog import Data_Driven_Control_Window_Dialog
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

    pid_dlg = PID_Control_Window_Dialog()
    qtbot.addWidget(pid_dlg)
    assert isinstance(pid_dlg.plot_widget, RealtimePlotWidget)
    pid_dlg.unit = "Temperature (C)"
    pid_dlg.init_plot()
    pid_dlg.time_var = [0.0, 0.1, 0.2]
    pid_dlg.system_values = [0.0, 1.0, 2.0]
    pid_dlg.setpoints = [2.0, 2.0, 2.0]
    pid_dlg.errors = [2.0, 1.0, 0.0]
    pid_dlg._update_plot()
    assert len(pid_dlg.plot_widget.curve("output").getData()[0]) == 3

    ddc_ard = Data_Driven_Control_Window_Dialog()
    qtbot.addWidget(ddc_ard)
    assert isinstance(ddc_ard.plot_prbs, RealtimePlotWidget)
    assert isinstance(ddc_ard.plot_ctl, RealtimePlotWidget)
    ddc_ard.plot_data["tc"] = [0.0, 0.1]
    ddc_ard.plot_data["uc"] = [0.0, 5.0]
    ddc_ard.plot_data["yc"] = [0.0, 2.5]
    ddc_ard._draw()
    assert len(ddc_ard.plot_prbs.curve("u").getData()[0]) == 2
    ddc_ard.timer.stop()

    ddc_ni = Data_Driven_Control_NIDAQ_Window_Dialog()
    qtbot.addWidget(ddc_ni)
    assert isinstance(ddc_ni.plot_prbs, RealtimePlotWidget)
    assert isinstance(ddc_ni.plot_ctl, RealtimePlotWidget)
    ddc_ni.dp["tt"] = [0.0, 0.1]
    ddc_ni.dp["rr"] = [1.0, 1.0]
    ddc_ni.dp["yt"] = [0.5, 0.9]
    ddc_ni.dp["ut"] = [2.0, 1.2]
    ddc_ni.draw()
    assert len(ddc_ni.plot_ctl.curve("y").getData()[0]) == 2
    ddc_ni.timer.stop()
