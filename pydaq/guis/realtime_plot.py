"""High-performance real-time plotting components powered by pyqtgraph.

Designed to replace Matplotlib's ``ax.clear()`` redraw loops across PYDAQ's
GUI dialogs and standalone acquisition/control windows while remaining 100%
compatible with headless/offscreen CI environments.
"""

from __future__ import annotations

import math
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence

import numpy as np

# PySide6 must come first: pyqtgraph uses the Qt binding already imported, and would pick PyQt6 if installed
from PySide6 import QtCore, QtGui, QtWidgets

# isort: split
import pyqtgraph as pg

# Safe cross-platform defaults (Linux, Windows, and offscreen CI)
pg.setConfigOptions(useOpenGL=False, antialias=False)

_OPEN_WINDOWS: list[QtWidgets.QWidget] = []


def get_open_plot_windows() -> list[QtWidgets.QWidget]:
    """Return currently tracked standalone PYDAQ plot windows."""
    return [w for w in _OPEN_WINDOWS if w is not None and not getattr(w, "_is_closed", False)]


def close_all_plot_windows() -> None:
    """Close and clear all tracked standalone PYDAQ plot windows."""
    for win in list(_OPEN_WINDOWS):
        try:
            win.close()
            win.deleteLater()
        except RuntimeError:
            pass
    _OPEN_WINDOWS.clear()


DEFAULT_PALETTE: tuple[str, ...] = (
    "#4EA8DE",  # sky blue
    "#FF9F1C",  # amber
    "#2EC4B6",  # teal
    "#E71D36",  # crimson
    "#A855F7",  # purple
    "#84CC16",  # lime
    "#F472B6",  # pink
    "#FACC15",  # yellow
    "#38BDF8",  # cyan
    "#FB923C",  # orange
)

_TRACE_WIDTH = 2.5
_INK = dict(
    zip(
        DEFAULT_PALETTE,
        (
            "#005452",
            "#973909",
            "#214788",
            "#811C39",
            "#562E85",
            "#36550E",
            "#822256",
            "#644800",
            "#004E72",
            "#742A1C",
        ),
    )
)
_INK.update(
    {
        "#33aaff": "#214788",
        "#ff5555": "#005452",
        "#66ff66": "#973909",
        "#1f77b4": "#005452",
        "#ff7f0e": "#973909",
    }
)

_STYLE = {
    "background": "#F1F5F8",
    "foreground": "#243E56",
    "title": "#16325F",
    "grid": "#BFCDD7",
}


class _PWMAxis(pg.AxisItem):
    """Label the voltage view with integer Arduino duty codes, including both endpoints."""

    def tickValues(self, minVal, maxVal, size):
        low, high = sorted((minVal, maxVal))
        minimum = (high - low) * self.scale * 24 / max(size, 1)
        step = next((n for n in (1, 3, 5, 15, 17, 51, 85) if n >= minimum), 255)
        ticks = [
            code / self.scale for code in range(0, 256, step) if low <= code / self.scale <= high
        ]
        return [(step / self.scale, ticks)]


class _ReadableAxis(pg.AxisItem):
    """Left axis that widens its tick step so short panels keep at least two numbers apart."""

    MIN_PIXELS = 20
    EDGE_PIXELS = 8  # pyqtgraph hides numbers that would cross the ends of the axis

    def tickSpacing(self, minVal, maxVal, size):
        levels = super().tickSpacing(minVal, maxVal, size)
        low, high = sorted((minVal, maxVal))
        if not levels or not size or high == low:
            return levels
        needed = self.MIN_PIXELS * (high - low) / size
        edge = self.EDGE_PIXELS * (high - low) / size

        def shown(step, offset):
            return (
                math.floor((high - edge - offset) / step)
                - math.ceil((low + edge - offset) / step)
                + 1
            )

        if levels[0][0] >= needed and shown(*levels[0]) >= 2:
            return levels
        power = 10 ** math.floor(math.log10(levels[0][0]))
        best = None  # the widest step that still shows two numbers, if none reaches the spacing
        for step in (s * power for s in (1, 2, 2.5, 5, 10, 20, 25, 50, 100)):
            if step < levels[0][0]:
                continue
            for offset in (
                0,
                step / 2,
            ):  # round values first, then halfway values such as -2.5 and 2.5
                if shown(step, offset) >= 2:
                    if step >= needed:
                        return [(step, offset)]
                    best = [(step, offset)]
                    break
        return best or levels

    def tickStrings(self, values, scale, spacing):
        # Halfway ticks need one more decimal than the step suggests (2.5 with a step of 5).
        return [f"{round(value * scale, 9):.10g}" for value in values]


def _style_axes(plot_item, style):
    fg = style["foreground"]
    for axis_name in ("left", "bottom"):
        axis = plot_item.getAxis(axis_name)
        axis.setPen(pg.mkPen(style["grid"]))
        axis.setTextPen(pg.mkPen(fg))
        axis.setZValue(plot_item.vb.zValue() - 1)
        axis.setStyle(maxTickLevel=1)
        axis.enableAutoSIPrefix(False)  # the label gives the unit; "(x0.001)" read as a second unit

    plot_item.showGrid(x=True, y=True, alpha=1.0)


def _adjust_trace_weight(curve):
    """Use Qt's fast raster path only for dense bands, after clipping and peak reduction."""
    _, y = curve.getData()
    if y is None:
        return
    # Vertical travel in full signal spans distinguishes noise from long smooth traces.
    dense = y.size > 64 and np.abs(np.diff(y)).sum() > 64 * np.ptp(y)
    pen = curve.parentItem().opts["pen"]
    width = 1 if dense else pen.widthF()
    if curve.opts["pen"].widthF() != width:
        stroke = QtGui.QPen(pen)
        stroke.setWidthF(width)
        curve.setPen(stroke)


def ensure_qapplication() -> QtWidgets.QApplication:
    """Return the active QApplication instance, creating one if needed."""
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication(sys.argv or ["pydaq"])
    return app


class RealtimePlotWidget(pg.GraphicsLayoutWidget):
    """Reusable multi-panel real-time plot widget embeddable in any Qt layout.

    Curves are registered once and updated in place via ``setData()``, avoiding
    full axes redraws. Peak auto-downsampling and view clipping are enabled on
    every panel so 50k–100k+ point waveforms render smoothly.
    """

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent=parent)
        self.setLocale(QtCore.QLocale.c())
        self.setBackground(_STYLE["background"])

        self._panels: dict[str, pg.PlotItem] = {}
        self._curves: dict[str, pg.PlotDataItem] = {}
        self._curve_panel: dict[str, str] = {}
        self._panel_color_idx: dict[str, int] = {}
        self._secondary_views: dict[str, pg.ViewBox] = {}
        self._secondary_scales: dict[str, float] = {}
        self._row_count = 0
        self._time_window: float | None = None
        self._x_end: float | None = None
        self.on_update: Callable[[np.ndarray], None] | None = None

    def add_panel(
        self,
        name: str,
        ylabel: str = "",
        xlabel: str = "",
        title: str = "",
        secondary_ylabel: str | None = None,
        secondary_scale: float | None = None,
        link_x_to: str | None = None,
    ) -> pg.PlotItem:
        """Add a stacked PlotItem row with grid, legend, peak downsampling, and optional right Y axis."""
        fg = _STYLE["foreground"]

        legend = pg.LegendItem(labelTextColor=fg, colCount=3, verSpacing=0)
        self.ci.addItem(legend, row=self._row_count, col=0)
        self._row_count += 1
        plot_item = self.addPlot(
            row=self._row_count, col=0, axisItems={"left": _ReadableAxis("left")}
        )
        plot_item.getAxis("left").setWidth(64)  # aligned panels, room for numbers and the label
        self._row_count += 1

        if title:
            plot_item.setTitle(title, color=_STYLE["title"], size="11pt")
        if ylabel:
            plot_item.setLabel("left", ylabel, color=fg)
        if xlabel:
            plot_item.setLabel("bottom", xlabel, color=fg)

        _style_axes(plot_item, _STYLE)
        plot_item.legend = legend
        plot_item.setClipToView(True)
        plot_item.setDownsampling(auto=True, mode="peak")

        if link_x_to is not None and link_x_to in self._panels:
            plot_item.setXLink(self._panels[link_x_to])

        self._panels[name] = plot_item
        self._panel_color_idx[name] = 0

        if secondary_ylabel is not None and secondary_scale is not None:
            self._attach_secondary_axis(
                name, plot_item, secondary_ylabel, float(secondary_scale), fg
            )

        return plot_item

    def add_pwm_axis(self, name: str):
        panel = self.panel(name)
        axis = _PWMAxis("right")
        panel.setAxisItems({"right": axis})
        axis.enableAutoSIPrefix(False)
        axis.setScale(255 / 5)
        axis.setPen(pg.mkPen(_STYLE["grid"]))
        axis.setTextPen(pg.mkPen(_STYLE["foreground"]))
        axis.setStyle(tickTextOffset=8)
        axis.setLabel("PWM (0–255)", color=_STYLE["foreground"])
        panel.showAxis("right")
        axis.setWidth(62)

    def _attach_secondary_axis(
        self,
        panel_name: str,
        plot_item: pg.PlotItem,
        ylabel: str,
        scale: float,
        fg: str,
    ) -> None:
        plot_item.showAxis("right")
        right_axis = plot_item.getAxis("right")
        right_axis.setLabel(ylabel, color=fg)
        right_axis.enableAutoSIPrefix(False)
        right_axis.setGrid(False)  # its lines fell between the primary ones and doubled the grid
        right_axis.setPen(pg.mkPen(fg))
        right_axis.setTextPen(pg.mkPen(fg))

        sec_vb = pg.ViewBox()
        plot_item.scene().addItem(sec_vb)
        right_axis.linkToView(sec_vb)
        sec_vb.setXLink(plot_item)

        self._secondary_views[panel_name] = sec_vb
        self._secondary_scales[panel_name] = scale

        def _sync_geometry() -> None:
            sec_vb.setGeometry(plot_item.vb.sceneBoundingRect())
            sec_vb.linkedViewChanged(plot_item.vb, sec_vb.XAxis)

        def _sync_y_range() -> None:
            _, (y_min, y_max) = plot_item.vb.viewRange()
            sec_vb.setYRange(y_min * scale, y_max * scale, padding=0.0)

        plot_item.vb.sigResized.connect(_sync_geometry)
        plot_item.vb.sigYRangeChanged.connect(lambda *_: _sync_y_range())
        _sync_geometry()
        _sync_y_range()

    def panel(self, name: str) -> pg.PlotItem:
        return self._panels[name]

    def set_panel_ylabel(self, name: str, ylabel: str) -> None:
        self._panels[name].setLabel("left", ylabel, color=_STYLE["foreground"])

    def set_panel_title(self, name: str, title: str) -> None:
        self._panels[name].setTitle(title or "", color=_STYLE["title"], size="11pt")

    def curve(self, curve_id: str) -> pg.PlotDataItem:
        return self._curves[curve_id]

    def add_curve(
        self,
        panel_name: str,
        curve_id: str,
        label: str = "",
        color: str | None = None,
        width: float = _TRACE_WIDTH,
        dashed: bool = False,
        step_mode: bool = False,
    ) -> pg.PlotDataItem:
        """Create and register a reusable PlotDataItem inside ``panel_name``."""
        if panel_name not in self._panels:
            raise KeyError(f"Unknown panel: {panel_name!r}")

        if color is None:
            # Skip the colors already in the panel, including the ones given explicitly
            used = {
                c.opts["pen"].color().name()
                for cid, c in self._curves.items()
                if self._curve_panel[cid] == panel_name and c.opts.get("pen") is not None
            }
            idx = self._panel_color_idx[panel_name]
            for _ in range(len(DEFAULT_PALETTE)):
                color = DEFAULT_PALETTE[idx % len(DEFAULT_PALETTE)]
                idx += 1
                if _INK.get(color, color).lower() not in used:
                    break
            self._panel_color_idx[panel_name] = idx

        color = _INK.get(color, color)
        pen_style = QtCore.Qt.PenStyle.DashLine if dashed else QtCore.Qt.PenStyle.SolidLine
        pen = pg.mkPen(color=color, width=width, style=pen_style)

        # One minimum and one maximum per pixel look the same as all the samples
        kwargs = {"pen": pen, "name": label or curve_id, "autoDownsampleFactor": 1.0}
        if step_mode:
            kwargs["stepMode"] = "right"

        curve = self._panels[panel_name].plot([], [], **kwargs)
        if width > 1:
            curve.curve.sigPlotChanged.connect(_adjust_trace_weight)
        self._curves[curve_id] = curve
        self._curve_panel[curve_id] = panel_name
        return curve

    def update_curve(
        self,
        curve_id: str,
        x: Sequence[float] | np.ndarray,
        y: Sequence[float] | np.ndarray,
        *,
        track_time: bool = True,
    ) -> None:
        """Update an existing curve in place without clearing axes or legends."""
        curve = self._curves[curve_id]
        x_arr = np.asarray(x, dtype=np.float64)
        y_arr = np.asarray(y, dtype=np.float64)

        n = min(x_arr.size, y_arr.size)
        if n == 0:
            curve.setData([], [])
            return

        if x_arr.size != n:
            x_arr = x_arr[:n]
        if y_arr.size != n:
            y_arr = y_arr[:n]

        curve.setData(x_arr, y_arr)
        if track_time:
            self._x_end = float(x_arr[-1])
            if self._time_window is not None:
                self.follow_last(self._time_window)
            if self.on_update is not None:
                self.on_update(x_arr)

        panel_name = self._curve_panel[curve_id]
        if panel_name in self._secondary_views:
            _, (y_min, y_max) = self._panels[panel_name].vb.viewRange()
            scale = self._secondary_scales[panel_name]
            self._secondary_views[panel_name].setYRange(y_min * scale, y_max * scale, padding=0.0)

    def follow_last(self, seconds: float | None) -> None:
        """Show only the last ``seconds`` of data, or everything with ``None``."""
        self._time_window = seconds
        for panel in self._panels.values():
            if seconds is None:
                panel.enableAutoRange(axis="x")
            elif self._x_end is not None:
                panel.setXRange(self._x_end - seconds, self._x_end, padding=0.0)

    def set_curve_visible(self, curve_id: str, visible: bool) -> None:
        self._curves[curve_id].setVisible(bool(visible))

    def clear_data(self) -> None:
        """Empty all curve buffers while preserving panels, axes, and legends."""
        for curve in self._curves.values():
            curve.setData([], [])


class RealtimePlotWindow(QtWidgets.QMainWindow):
    """Standalone real-time plot window for scripts, notebooks, and GUI tabs."""

    closed = QtCore.Signal()

    def __init__(
        self,
        title: str = "PYDAQ Real-Time Plot",
        size: tuple[int, int] = (960, 560),
        parent: QtWidgets.QWidget | None = None,
        live: bool = False,
    ) -> None:
        ensure_qapplication()
        super().__init__(parent=parent)
        self.setLocale(QtCore.QLocale.c())
        self.setWindowTitle(title)
        self.resize(*size)

        self.plot_widget = RealtimePlotWidget(parent=self)
        self.setCentralWidget(self.plot_widget)
        self._is_closed = False
        self._build_tools(live)
        _OPEN_WINDOWS.append(self)

    def _build_tools(self, live: bool) -> None:
        """View tools for every plot; time windows and sampling status only for live acquisition."""
        bar = self.addToolBar("View")
        bar.setMovable(False)
        bar.addAction("Reset view", self.reset_view)
        if live:
            group = QtGui.QActionGroup(self)
            for text, seconds in (("Full", None), ("Last 10 s", 10.0), ("Last 30 s", 30.0)):
                action = bar.addAction(text)
                action.setCheckable(True)
                action.setChecked(seconds is None)
                group.addAction(action)
                action.triggered.connect(lambda _=False, s=seconds: self.plot_widget.follow_last(s))
        self._crosshair = bar.addAction("Crosshair")
        self._crosshair.setCheckable(True)
        self._crosshair.toggled.connect(self._toggle_crosshair)
        bar.addAction("Save PNG…", self.save_png)
        spacer = QtWidgets.QWidget()
        spacer.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Preferred
        )
        bar.addWidget(spacer)
        self.readout = QtWidgets.QLabel()
        # Room for the widest reading, so the toolbar does not clip it after layout
        self.readout.setMinimumWidth(
            self.readout.fontMetrics().horizontalAdvance("x -0.0000e-00   y -0.0000e-00  ")
        )
        bar.addWidget(self.readout)
        self._lines: dict[str, tuple[pg.InfiniteLine, pg.InfiniteLine]] = {}
        self.plot_widget.scene().sigMouseMoved.connect(self._move_crosshair)
        if live:
            self.stats = QtWidgets.QLabel()
            self.statusBar().addPermanentWidget(self.stats)
            self.plot_slice = slice(None)
            self._stats_x = np.empty(0)
            self._stats_at = -math.inf
            self._stats_timer = QtCore.QTimer(self, singleShot=True, interval=500)
            self._stats_timer.timeout.connect(self._show_stats)
            self.plot_widget.on_update = self._queue_stats

    def reset_view(self) -> None:
        for panel in self.plot_widget._panels.values():
            panel.enableAutoRange(axis="y")
        self.plot_widget.follow_last(self.plot_widget._time_window)

    def save_png(self) -> None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save plot", "plot.png", "PNG image (*.png)"
        )
        if path:
            self.plot_widget.grab().save(path, "PNG")

    def _toggle_crosshair(self, on: bool) -> None:
        pen = pg.mkPen(_STYLE["foreground"], width=1, style=QtCore.Qt.PenStyle.DashLine)
        for name, panel in self.plot_widget._panels.items():
            if name not in self._lines:
                self._lines[name] = (
                    pg.InfiniteLine(angle=90, pen=pen),
                    pg.InfiniteLine(angle=0, pen=pen),
                )
                for line in self._lines[name]:
                    panel.addItem(line, ignoreBounds=True)
            for line in self._lines[name]:
                line.setVisible(on)
        if not on:
            self.readout.setText("")

    def _move_crosshair(self, pos: QtCore.QPointF) -> None:
        if not self._crosshair.isChecked():
            return
        for name, panel in self.plot_widget._panels.items():
            if panel.sceneBoundingRect().contains(pos):
                point = panel.vb.mapSceneToView(pos)
                vertical, horizontal = self._lines[name]
                vertical.setPos(point.x())
                horizontal.setPos(point.y())
                self.readout.setText(f"x {point.x():.4g}   y {point.y():.4g}")
                return

    def _queue_stats(self, x: np.ndarray) -> None:
        # Recomputing on every frame would cost time on long sessions; refresh at most twice a second.
        self._stats_x = x
        if time.monotonic() - self._stats_at >= 0.5:
            self._show_stats()
        elif not self._stats_timer.isActive():
            self._stats_timer.start()

    def _show_stats(self) -> None:
        self._stats_at = time.monotonic()
        x = self._stats_x
        steps = np.diff(x)
        if not steps.size:
            self.stats.setText(f"Samples {x.size}")
            return
        period = float(np.median(steps))
        stride = self.plot_slice.step or 1
        if stride > 1:
            self.stats.setText(
                f"Samples {self.plot_slice.stop}  ·  Period {period * 1e3 / stride:.3g} ms  ·  Display 1/{stride}"
            )
            return
        gaps = int(np.count_nonzero(steps > 1.5 * period))
        self.stats.setText(f"Samples {x.size}  ·  Period {period * 1e3:.3g} ms  ·  Gaps {gaps}")

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self._is_closed = True
        if self in _OPEN_WINDOWS:
            _OPEN_WINDOWS.remove(self)
        self.closed.emit()
        super().closeEvent(event)

    def connect_close(self, callback: Callable[[object], None]) -> None:
        """Connect a Matplotlib-style close callback ``callback(event)`` to window close."""
        self.closed.connect(lambda: callback(None))

    def process_events(self) -> None:
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.processEvents()

    def show_blocking(self) -> None:
        """Show the window and block until closed in standalone interactive scripts.

        In a Jupyter notebook the plot is displayed in the cell instead. In
        offscreen/CI environments or when an outer Qt event loop is already
        active (e.g., launched from PydaqGui), returns without nesting a
        blocking exec loop.
        """
        _show_window_blocking(self)

    def configure_standard(
        self,
        ylabel: str = "Voltage (V)",
        xlabel: str = "Time (s)",
        title: str = "",
        secondary_ylabel: str | None = None,
        secondary_scale: float | None = None,
    ) -> pg.PlotItem:
        return self.plot_widget.add_panel(
            "main",
            ylabel=ylabel,
            xlabel=xlabel,
            title=title,
            secondary_ylabel=secondary_ylabel,
            secondary_scale=secondary_scale,
        )

    def configure_lqr(
        self,
        active_plots: Sequence[str] = ("y", "x", "e", "u"),
        show_pwm_axis: bool = False,
    ) -> None:
        labels = {
            "y": "Outputs (y)",
            "x": "States (x)",
            "e": "State Error (e)",
            "u": "Control Effort (u) [V]",
        }
        active = [k for k in active_plots if k in labels]
        first_panel: str | None = None
        for idx, key in enumerate(active):
            is_last = idx == len(active) - 1
            sec_label = "PWM Duty Cycle" if (key == "u" and show_pwm_axis) else None
            sec_scale = 51.0 if (key == "u" and show_pwm_axis) else None
            self.plot_widget.add_panel(
                key,
                ylabel=labels[key],
                xlabel="Time (s)" if is_last else "",
                secondary_ylabel=sec_label,
                secondary_scale=sec_scale,
                link_x_to=first_panel,
            )
            if first_panel is None:
                first_panel = key

    def update_channel_series(
        self,
        x_values: Mapping[str, Sequence[float]] | Sequence[float],
        y1_values: Mapping[str, Sequence[float]],
        y2_values: Mapping[str, Sequence[float]] | None = None,
        y1_label: str = "Original Data",
        y2_label: str = "Filtered Data",
    ) -> None:
        """Dynamically register per-channel curves on first sight and update in place."""
        if "main" not in self.plot_widget._panels:
            self.configure_standard()

        for ch, y1 in y1_values.items():
            x = x_values[ch] if isinstance(x_values, Mapping) else x_values
            cid1 = f"y1:{ch}"
            if cid1 not in self.plot_widget._curves:
                self.plot_widget.add_curve("main", cid1, label=f"{y1_label} ({ch})")
            self.plot_widget.update_curve(cid1, x, y1)

            if y2_values is not None and ch in y2_values and len(y2_values[ch]) > 0:
                cid2 = f"y2:{ch}"
                if cid2 not in self.plot_widget._curves:
                    self.plot_widget.add_curve(
                        "main", cid2, label=f"{y2_label} ({ch})", dashed=True
                    )
                self.plot_widget.update_curve(cid2, x, y2_values[ch])

    def update_lqr(
        self,
        time_values: Sequence[float],
        y_values: Mapping[str, Sequence[float]],
        x_state_values: Mapping[str, Sequence[float]],
        e_values: Mapping[str, Sequence[float]],
        u_values: Mapping[str, Sequence[float]],
    ) -> None:
        """Update all active LQR panels in place."""
        panel_data = (
            ("y", y_values, "Output", False),
            ("x", x_state_values, "State", False),
            ("e", e_values, "Error", False),
            ("u", u_values, "Control", True),
        )
        for panel_key, series_map, prefix, step_mode in panel_data:
            if panel_key not in self.plot_widget._panels:
                continue
            for ch, vals in series_map.items():
                cid = f"{panel_key}:{ch}"
                if cid not in self.plot_widget._curves:
                    self.plot_widget.add_curve(
                        panel_key,
                        cid,
                        label=f"{prefix} ({ch})",
                        step_mode=step_mode,
                    )
                self.plot_widget.update_curve(cid, time_values, vals)


def _track_window(win: QtWidgets.QMainWindow) -> None:
    """Register a standalone Qt result window in _OPEN_WINDOWS with safe cleanup."""
    win._is_closed = False
    _OPEN_WINDOWS.append(win)


def _is_jupyter_notebook() -> bool:
    """Return True when running inside a Jupyter kernel."""
    ipython = sys.modules.get("IPython")
    return ipython is not None and type(ipython.get_ipython()).__name__ == "ZMQInteractiveShell"


def _display_in_jupyter(win: QtWidgets.QMainWindow) -> None:
    """Display a picture of the window in the notebook cell and close the window."""
    from IPython.display import Image, display

    buffer = QtCore.QBuffer()
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    win.grab().save(buffer, "PNG")
    win.blockSignals(True)  # It is not the user who closes this window
    win.close()
    display(Image(data=buffer.data().data()))


def _show_window_blocking(win: QtWidgets.QMainWindow) -> None:
    """Show a standalone Qt window and block only in interactive standalone scripts."""
    import shiboken6

    if not shiboken6.isValid(win) or getattr(win, "_is_closed", False):
        return
    win.show()
    app = QtWidgets.QApplication.instance()
    if app is not None:
        app.processEvents()
    if _is_jupyter_notebook() and not getattr(app, "_pydaq_window", None):
        _display_in_jupyter(win)
        return
    if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
        return
    if app is None or QtCore.QAbstractEventDispatcher.instance() is None:
        return
    if not getattr(app, "_pydaq_window", None) and not getattr(win, "_is_closed", False):
        loop = QtCore.QEventLoop()
        if hasattr(win, "closed"):
            win.closed.connect(loop.quit)
        loop.exec()


class _TrackedMainWindow(QtWidgets.QMainWindow):
    """Lightweight tracked QMainWindow base for PYDAQ analysis/equation windows."""

    closed = QtCore.Signal()

    def __init__(
        self,
        title: str = "PYDAQ",
        size: tuple[int, int] = (900, 560),
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        ensure_qapplication()
        super().__init__(parent=parent)
        self.setLocale(QtCore.QLocale.c())
        self.setWindowTitle(title)
        self.resize(*size)
        _track_window(self)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self._is_closed = True
        if self in _OPEN_WINDOWS:
            _OPEN_WINDOWS.remove(self)
        self.closed.emit()
        super().closeEvent(event)

    def show_blocking(self) -> None:
        _show_window_blocking(self)


def show_pid_equation_label(
    layout: QtWidgets.QLayout,
    kp: float | None,
    ki: float | None,
    kd: float | None,
) -> QtWidgets.QLabel | None:
    """Render the active PID control law into a Qt layout using clean HTML/Unicode."""
    parts: list[str] = []
    if kp is not None:
        parts.append(f"{kp:.2f} &middot; <i>e</i>(<i>t</i>)")
    if ki is not None:
        parts.append(f"{ki:.2f} &int;<sub>0</sub><sup><i>t</i></sup> <i>e</i>(&tau;) d&tau;")
    if kd is not None:
        parts.append(f"{kd:.2f} (d/d<i>t</i>) <i>e</i>(<i>t</i>)")
    if not parts:
        return None

    html = "<i>u</i>(<i>t</i>) = " + " + ".join(parts)
    item = layout.itemAt(0)
    if item is not None and isinstance(item.widget(), QtWidgets.QLabel):
        label = item.widget()
        label.setText(html)
        return label
    label = QtWidgets.QLabel(html)
    label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    label.setWordWrap(True)
    label.setStyleSheet(
        "background-color: #D0DFE9; color: #16325F; font-size: 16px; "
        "font-family: Georgia, 'Times New Roman', serif; padding: 10px; "
        "border-radius: 4px;"
    )

    for i in reversed(range(layout.count())):
        item = layout.itemAt(i)
        widget_to_remove = item.widget() if item is not None else None
        if widget_to_remove is not None:
            layout.removeWidget(widget_to_remove)
            widget_to_remove.setParent(None)
    layout.addWidget(label)
    return label


def show_model_results_window(
    y: np.ndarray,
    yhat: np.ndarray,
    residuals: Sequence,
    cross_corr: Sequence,
    metrics_namelist: Sequence[str],
    metrics_vallist: Sequence[str],
    title_main: str = "Free run simulation",
    title_residuals: str = "Residual Analysis - Autocorrelation",
    title_cross_corr: str = "Residual Analysis - Cross-Correlation",
    xlabel_main: str = "Samples",
    ylabel_main: str = "y, y\u0302",
    ylabel_residuals: str = "e\u00b2",
    ylabel_cross_corr: str = "x\u2081e",
    data_color: str = "#4EA8DE",
    model_color: str = "#FF9F1C",
    linewidth: float = 1.8,
    model_panel: Mapping | None = None,
) -> _TrackedMainWindow:
    """Display system identification validation plots, residuals, and metrics table.

    ``model_panel`` adds the model equation, any ARX transfer functions, the ERR table,
    and actions to copy LaTeX, export a Markdown report or save the fitted model.
    """
    win = _TrackedMainWindow(
        "PYDAQ - System Identification Results", size=(1360, 720) if model_panel else (1120, 680)
    )
    central = QtWidgets.QWidget(win)
    h_layout = QtWidgets.QHBoxLayout(central)

    central.setStyleSheet(
        "background: #E3EBF1; color: #16325F;"
        "QPushButton { background: #F5F8FA; border: 1px solid #526C83; border-radius: 4px; padding: 5px 10px; }"
        "QPushButton:hover { background: #CBE4EA; border-color: #005E5D; }"
        "QPushButton:pressed { background: #9FC9D3; border-color: #003D40; padding: 6px 9px 4px 11px; }"
    )
    data_color = _INK.get(data_color, data_color)
    model_color = _INK.get(model_color, model_color)
    linewidth = max(linewidth, _TRACE_WIDTH)
    style = _STYLE
    fg = style["foreground"]

    glw = pg.GraphicsLayoutWidget(parent=central)
    glw.setBackground(style["background"])

    def _style_plot(plot_item: pg.PlotItem, title: str, xlabel: str, ylabel: str) -> None:
        plot_item.setTitle(title, color=style.get("title", fg), size="11pt")
        plot_item.setLabel("bottom", xlabel, color=fg)
        plot_item.setLabel("left", ylabel, color=fg)
        _style_axes(plot_item, style)
        plot_item.setClipToView(True)
        plot_item.setDownsampling(auto=True, mode="peak")

    # Row 0: Free-run simulation spanning both plot columns
    p_main = glw.addPlot(row=1, col=0, colspan=2)
    _style_plot(p_main, title_main, xlabel_main, ylabel_main)
    legend = pg.LegendItem(labelTextColor=fg, colCount=2)
    glw.addItem(legend, row=0, col=0, colspan=2)
    p_main.legend = legend
    y_arr = np.asarray(y, dtype=np.float64).ravel()
    yhat_arr = np.asarray(yhat, dtype=np.float64).ravel()
    p_main.plot(
        np.arange(y_arr.size),
        y_arr,
        pen=pg.mkPen(color=data_color, width=linewidth),
        name="Measured",
    )
    p_main.plot(
        np.arange(yhat_arr.size),
        yhat_arr,
        pen=pg.mkPen(color=model_color, width=linewidth, style=QtCore.Qt.PenStyle.DashLine),
        name="Predicted",
    )

    # Row 1, col 0: Residual autocorrelation
    p_res = glw.addPlot(row=2, col=0)
    _style_plot(p_res, title_residuals, "Lag", ylabel_residuals)
    res_vals = np.asarray(residuals[0], dtype=np.float64).ravel()
    p_res.plot(np.arange(res_vals.size), res_vals, pen=pg.mkPen(color=data_color, width=linewidth))
    if len(residuals) >= 3:
        lo, hi = sorted((float(residuals[1]), float(residuals[2])))
        band = pg.LinearRegionItem(
            values=[lo, hi],
            orientation="horizontal",
            movable=False,
            brush=pg.mkBrush(100, 149, 237, 75),
            pen=pg.mkPen(None),
        )
        p_res.addItem(band)
    p_res.setYRange(-1.0, 1.0)

    # Row 1, col 1: Cross-correlation
    p_cc = glw.addPlot(row=2, col=1)
    _style_plot(p_cc, title_cross_corr, "Lag", ylabel_cross_corr)
    cc_vals = np.asarray(cross_corr[0], dtype=np.float64).ravel()
    p_cc.plot(np.arange(cc_vals.size), cc_vals, pen=pg.mkPen(color=data_color, width=linewidth))
    if len(cross_corr) >= 3:
        lo, hi = sorted((float(cross_corr[1]), float(cross_corr[2])))
        band_cc = pg.LinearRegionItem(
            values=[lo, hi],
            orientation="horizontal",
            movable=False,
            brush=pg.mkBrush(100, 149, 237, 75),
            pen=pg.mkPen(None),
        )
        p_cc.addItem(band_cc)
    p_cc.setYRange(-1.0, 1.0)
    for panel in (p_main, p_res, p_cc):
        for series in panel.listDataItems():
            series.curve.sigPlotChanged.connect(_adjust_trace_weight)
            _adjust_trace_weight(series.curve)

    h_layout.addWidget(glw, stretch=3)

    # Right side: Metrics table
    table = QtWidgets.QTableWidget(len(metrics_namelist), 2, central)
    table.setHorizontalHeaderLabels(["Metrics", "Values"])
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setStyleSheet(
        "QHeaderView::section { background: #C7D7E2; color: #16325F; padding: 5px; }"
    )
    for row_idx, (m_name, m_val) in enumerate(zip(metrics_namelist, metrics_vallist)):
        table.setItem(row_idx, 0, QtWidgets.QTableWidgetItem(str(m_name)))
        table.setItem(row_idx, 1, QtWidgets.QTableWidgetItem(str(m_val)))
    table.horizontalHeader().setStretchLastSection(True)
    table.resizeColumnsToContents()
    if model_panel:
        h_layout.addWidget(_model_panel(win, central, table, model_panel), stretch=2)
    else:
        h_layout.addWidget(table, stretch=1)

    win.setCentralWidget(central)
    win.plot_layout = glw
    win.validation_plot = p_main
    win.metrics_table = table
    win.show_blocking()
    return win


def _result_equation_label(html, parent, *, wrap=True):
    label = QtWidgets.QLabel(html, parent)
    label.setWordWrap(wrap)
    label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setStyleSheet(
        "font-size: 15px; font-family: Georgia, 'Times New Roman', serif; padding: 2px;"
    )
    return label


def _result_equation_page(blocks, note=None):
    page = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(page)
    layout.setContentsMargins(6, 3, 6, 3)
    if note:
        caption = QtWidgets.QLabel(note, page)
        caption.setWordWrap(True)
        caption.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(caption)
    for block in blocks:
        layout.addWidget(_result_equation_label(block, page, wrap=note is None))
    layout.addStretch()
    view = QtWidgets.QScrollArea()
    view.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
    view.setWidgetResizable(True)
    view.setWidget(page)
    return view


def _validation_text(validation):
    rrse = validation["rrse"]
    score = f"{rrse:.4g}" if np.isfinite(rrse) else "Unavailable"
    return (
        f"{validation['model']}\nValidation RRSE {score}\n"
        f"{validation['training']} training samples · {validation['validation']} validation samples"
    )


def _model_panel(win, parent, metrics_table, panel):
    """Side column of the results window: warning, equation, ERR table, metrics and report actions."""
    column = QtWidgets.QWidget(parent)
    layout = QtWidgets.QVBoxLayout(column)
    layout.setContentsMargins(0, 0, 0, 0)
    validation = panel.get("validation")
    if validation:
        win.validation_summary = QtWidgets.QLabel(_validation_text(validation), column)
        win.validation_summary.setWordWrap(True)
        win.validation_summary.setAccessibleName("Validation summary")
        win.validation_summary.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        win.validation_summary.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        win.validation_summary.setStyleSheet(
            "background:#D0DFE9; color:#16325F; padding:10px; font-weight:bold;"
        )
        layout.addWidget(win.validation_summary)
    win.warning = QtWidgets.QLabel(panel.get("warning") or "", column)
    win.warning.setWordWrap(True)
    win.warning.setStyleSheet("color:#85390F; background:#FFF2E9; padding:6px;")
    win.warning.setHidden(not panel.get("warning"))
    layout.addWidget(win.warning)
    if validation:
        layout.addWidget(metrics_table, 1)
    transfers = panel.get("transfers", {})
    if transfers:
        tabs = QtWidgets.QTabWidget(column)
        tabs.setDocumentMode(True)
        tabs.setMinimumHeight(128)
        tabs.setMaximumHeight(156)
        tabs.addTab(_result_equation_page(panel["html_blocks"]), "ARX equation")
        for domain, section in transfers.items():
            blocks = [section["html"]] if "html" in section else []
            tabs.addTab(_result_equation_page(blocks, section["note"]), domain)
        layout.addWidget(tabs, 1)
    else:
        for block in panel["html_blocks"]:
            layout.addWidget(_result_equation_label(block, column))
    header, *rows = panel["err_rows"]
    win.err_table = QtWidgets.QTableWidget(len(rows), len(header), column)
    win.err_table.setHorizontalHeaderLabels(header)
    win.err_table.verticalHeader().setVisible(False)
    win.err_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
    win.err_table.setStyleSheet(metrics_table.styleSheet())
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            win.err_table.setItem(r, c, QtWidgets.QTableWidgetItem(str(value).strip()))
    win.err_table.horizontalHeader().setStretchLastSection(True)
    win.err_table.resizeColumnsToContents()
    layout.addWidget(win.err_table, 2)
    if not validation:
        layout.addWidget(metrics_table, 1)
    win.equation_texts = list(panel["equation_texts"])
    win.equation_texts.extend(
        section["latex"] for section in transfers.values() if "latex" in section
    )
    latex = "\n".join(text.strip("$") for text in win.equation_texts[1:])
    copy = QtWidgets.QPushButton("Copy LaTeX", column)
    copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard().setText(latex))
    export = QtWidgets.QPushButton("Export report…", column)
    export.clicked.connect(lambda: _export_model_report(win, metrics_table, panel))
    buttons = QtWidgets.QHBoxLayout()
    buttons.addWidget(copy)
    buttons.addWidget(export)
    if save_model := panel.get("save_model"):
        save = QtWidgets.QPushButton("Save model…", column)
        save.clicked.connect(lambda: _export_fitted_model(win, save_model))
        buttons.addWidget(save)
    layout.addLayout(buttons)
    if compare := panel.get("compare"):
        win.compare_button = QtWidgets.QPushButton("Compare models…", column)
        win.compare_button.clicked.connect(lambda: compare(win))
        layout.addWidget(win.compare_button)
    if offline := panel.get("offline"):
        win.offline_button = QtWidgets.QPushButton("Automatic selection…", column)
        win.offline_button.clicked.connect(lambda: offline(win))
        layout.addWidget(win.offline_button)
    if pareto := panel.get("pareto"):
        win.pareto_button = QtWidgets.QPushButton("Pareto analysis…", column)
        win.pareto_button.clicked.connect(lambda: pareto(win))
        layout.addWidget(win.pareto_button)
    return column


def show_identification_comparison(time, measured, predictions, rows, save_candidate, parent):
    win = _TrackedMainWindow(
        "PYDAQ - Compare identification models", size=(920, 620), parent=parent
    )
    win.setWindowFlag(QtCore.Qt.WindowType.Window, True)
    win.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
    page = QtWidgets.QWidget(win)
    page.setStyleSheet(
        "QPushButton { background: #F5F8FA; border: 1px solid #526C83; border-radius: 4px; padding: 5px 10px; }"
        "QPushButton:hover { background: #CBE4EA; border-color: #005E5D; }"
        "QPushButton:pressed { background: #9FC9D3; border-color: #003D40; padding: 6px 9px 4px 11px; }"
    )
    layout = QtWidgets.QVBoxLayout(page)
    summary = QtWidgets.QLabel(f"{len(time)} shared validation samples · Free-run prediction", page)
    layout.addWidget(summary)
    win.plot = RealtimePlotWidget(parent=page)
    win.plot.add_panel("comparison", ylabel="Output", xlabel="Experiment time (s)")
    for (key, label), values in zip(
        (("measured", "Measured"), ("original", "Original"), ("candidate", "Candidate")),
        (measured, *predictions),
    ):
        win.plot.add_curve("comparison", key, label=label, dashed=key != "measured")
        win.plot.update_curve(key, time, values)
    layout.addWidget(win.plot, 1)
    win.table = QtWidgets.QTableWidget(len(rows), 3, page)
    win.table.setHorizontalHeaderLabels(["Model", "Terms", "Validation RRSE"])
    win.table.setVerticalHeaderLabels(["Original", "Candidate"])
    win.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
    for index, (label, terms, rrse) in enumerate(rows):
        score = f"{rrse:.5g}" if np.isfinite(rrse) else "Unavailable"
        for column, value in enumerate((label, str(terms), score)):
            cell = QtWidgets.QTableWidgetItem(value)
            cell.setToolTip(value)
            win.table.setItem(index, column, cell)
    win.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
    win.table.resizeColumnToContents(2)
    win.table.setMaximumHeight(105)
    layout.addWidget(win.table)
    save = QtWidgets.QPushButton("Save candidate model…", page)
    save.clicked.connect(lambda: _export_fitted_model(win, save_candidate))
    layout.addWidget(save, alignment=QtCore.Qt.AlignmentFlag.AlignRight)
    win.setCentralWidget(page)
    win.show()
    return win


def _export_fitted_model(win, save_model):
    dialog = QtWidgets.QFileDialog(win, "Save model")
    dialog.setAcceptMode(QtWidgets.QFileDialog.AcceptMode.AcceptSave)
    dialog.setNameFilter("SysIdentPy model (*.syspy)")
    dialog.setDefaultSuffix("syspy")
    dialog.selectFile("model.syspy")
    if not dialog.exec():
        return
    try:
        save_model(dialog.selectedFiles()[0])
    except Exception as error:
        QtWidgets.QMessageBox.warning(win, "Could not save model", str(error))


def _export_model_report(win, metrics_table, panel):
    path, _ = QtWidgets.QFileDialog.getSaveFileName(
        win, "Export report", "model_report.md", "Markdown (*.md)"
    )
    if not path:
        return

    def table(rows):
        rows = [[str(v).strip() for v in row] for row in rows]
        return "\n".join(
            [
                "| " + " | ".join(rows[0]) + " |",
                "|" + " --- |" * len(rows[0]),
                *("| " + " | ".join(row) + " |" for row in rows[1:]),
            ]
        )

    metrics = [["Metric", "Value"]] + [
        [metrics_table.item(r, 0).text(), metrics_table.item(r, 1).text()]
        for r in range(metrics_table.rowCount())
    ]
    parts = ["# PYDAQ identification report", ""]
    if panel.get("validation"):
        parts += [
            "## Validation summary",
            "",
            *_validation_text(panel["validation"]).splitlines(),
            "",
        ]
    if panel.get("warning"):
        parts += [f"> {panel['warning']}", ""]
    parts += ["## Model", "", *(f"{text}\n" for text in panel["equation_texts"][1:])]
    for domain, section in panel.get("transfers", {}).items():
        parts += [f"### {domain}", ""]
        if "latex" in section:
            parts += [section["latex"], ""]
        parts += [section["note"], ""]
    parts += [
        "## Regressors",
        "",
        table(panel["err_rows"]),
        "",
        "## Validation metrics",
        "",
        table(metrics),
        "",
    ]
    with open(path, "w", encoding="utf-8") as report:
        report.write("\n".join(parts))


def show_equation_window(
    equation_texts: Sequence[str],
    html_blocks: Sequence[str],
    title: str = "PYDAQ - Mathematical Model",
) -> _TrackedMainWindow:
    """Display the identified mathematical model and its available transfer functions."""
    win = _TrackedMainWindow(title, size=(760, 420))
    win.equation_texts = list(equation_texts)

    central = QtWidgets.QWidget(win)
    central.setStyleSheet("background-color: #D0DFE9; color: #16325F;")
    layout = QtWidgets.QVBoxLayout(central)
    layout.setContentsMargins(24, 20, 24, 20)
    layout.setSpacing(12)

    heading = QtWidgets.QLabel("Mathematical Model", central)
    heading.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    heading.setStyleSheet("font-size: 20px; font-weight: bold; color: #16325F;")
    layout.addWidget(heading)

    divider = QtWidgets.QFrame(central)
    divider.setFrameShape(QtWidgets.QFrame.Shape.HLine)
    divider.setStyleSheet("background-color: #007574; max-height: 2px;")
    layout.addWidget(divider)

    layout.addStretch(1)
    for block in html_blocks:
        lbl = QtWidgets.QLabel(block, central)
        lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        lbl.setStyleSheet(
            "font-size: 16px; color: #16325F; "
            "font-family: Georgia, 'Times New Roman', serif; padding: 4px;"
        )
        layout.addWidget(lbl)
    layout.addStretch(2)

    scroll = QtWidgets.QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(central)
    win.setCentralWidget(scroll)
    win.show_blocking()
    return win
