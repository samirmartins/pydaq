"""Static-curve settings and the interactive identification Pareto front."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from functools import partial
from importlib.metadata import version
from pathlib import Path
from threading import Event
from time import monotonic

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

from ..utils.base import align_held_input_for_plot
from ..utils.identification import IdentificationFit
from ..utils.live_identification import LiveHistory
from ..utils.multiobjective_identification import (
    evaluate_family,
    pareto_settings,
    pareto_weights,
    score_selected_model,
)
from ..utils.offline_identification import SearchCancelled, offline_partition, save_search_report
from ..utils.static_identification import (
    StaticCurve,
    StaticSweepSettings,
    compare_theory_to_measurements,
    static_range_issue,
)
from .presentation import style_dialog
from .realtime_plot import RealtimePlotWidget


@dataclass(frozen=True)
class ParetoSetup:
    curve: StaticCurve | None = None
    method: str = "ails"
    count: int = 10
    gain: bool = False
    preview_count: int = 5
    sweep: StaticSweepSettings | None = None
    experimental_curve: StaticCurve | None = None

    @property
    def theory_agreement(self):
        if self.experimental_curve is not None:
            return compare_theory_to_measurements(self.curve, self.experimental_curve)
        return None

    @property
    def weights(self):
        return pareto_weights(self.count, objectives=3 if self.gain else 2)

    @property
    def source(self):
        return self.curve.source if self.curve is not None else "Automatic"

    def input_range(self, *, arduino=False):
        if self.curve is not None:
            return self.curve.input_range
        levels = self.sweep.low, self.sweep.high
        return tuple(int(value / 5 * 255) * 5 / 255 for value in levels) if arduino else levels


class ParetoConfigDialog(W.QDialog):
    def __init__(
        self, setup=None, parent=None, *, allow_sweep=True, excitation_range=None, arduino=False
    ):
        super().__init__(parent)
        self.setWindowTitle("PYDAQ — Multiobjective identification settings")
        self.setup = setup
        self.allow_sweep = allow_sweep
        self.excitation_range, self.arduino = excitation_range, arduino
        self.resize(540, 260)
        root = W.QVBoxLayout(self)
        form = self._main_form = W.QFormLayout()
        root.addLayout(form)
        self.method = W.QComboBox()
        self.method.addItem("AILS · estimate coefficients of one structure", "ails")
        self.method.addItem("MERR · select term structures", "merr")
        self.source = W.QComboBox()
        self.source.addItem("Import static points", "imported")
        self.source.addItem("Theoretical polynomial", "theoretical")
        if allow_sweep:
            self.source.addItem("Measure with an automatic static sweep", "sweep")
        self.file = W.QLineEdit(placeholderText="Input, output and optional gain columns")
        browse = W.QPushButton("Browse…")
        browse.clicked.connect(lambda: self._browse(self.file))
        self.file_row = W.QHBoxLayout()
        self.file_row.addWidget(self.file, 1)
        self.file_row.addWidget(browse)
        self.coefficients = W.QLineEdit("0, 0.5")
        self._retained_experiment = setup.experimental_curve if setup else None
        self.experimental_file = W.QLineEdit(placeholderText="Optional measured points")
        if self._retained_experiment is not None:
            self.experimental_file.setPlaceholderText(self._retained_experiment.description)
        experimental_browse = W.QPushButton("Browse…")
        experimental_browse.clicked.connect(lambda: self._browse(self.experimental_file))
        clear = W.QPushButton("Clear")
        clear.clicked.connect(self._clear_experiment)
        self.experimental_row = W.QHBoxLayout()
        self.experimental_row.addWidget(self.experimental_file, 1)
        self.experimental_row.addWidget(experimental_browse)
        self.experimental_row.addWidget(clear)
        self.low = W.QDoubleSpinBox(minimum=-10, maximum=10, decimals=3, value=0, suffix=" V")
        self.high = W.QDoubleSpinBox(minimum=-10, maximum=10, decimals=3, value=5, suffix=" V")
        self.range_row = W.QHBoxLayout()
        self.range_row.addWidget(self.low, 1)
        self.range_row.addWidget(W.QLabel("to"))
        self.range_row.addWidget(self.high, 1)
        self.points = W.QSpinBox(minimum=1, maximum=101, value=10)
        self.minimum_hold = W.QDoubleSpinBox(minimum=0.1, maximum=120, value=0.8, suffix=" s")
        self.maximum_hold = W.QDoubleSpinBox(minimum=0.2, maximum=600, value=8.0, suffix=" s")
        self.tolerance = W.QDoubleSpinBox(
            minimum=0.001, maximum=2, decimals=3, value=0.025, suffix=" V"
        )
        self.return_sweep = W.QCheckBox("Return sweep")
        self.branch = W.QComboBox()
        self.branch.addItem("Ascending", "ascending")
        self.branch.addItem("Descending", "descending")
        self.gain = W.QCheckBox("Include static gain")
        self.gain.setToolTip("Use static gain error as a third objective.")
        self.count = W.QSpinBox(minimum=2, maximum=10000, value=10)
        self.preview_count = W.QSpinBox(minimum=2, maximum=10000, value=5)

        form.addRow("Method", self.method)
        form.addRow("Static curve", self.source)
        form.addRow("Curve file", self.file_row)
        form.addRow("Coefficients (ascending)", self.coefficients)
        form.addRow("Input range", self.range_row)

        self.coverage = W.QLabel(wordWrap=True)
        root.addWidget(self.coverage)
        self.note = W.QLabel(wordWrap=True)
        self.note.hide()
        root.addWidget(self.note)

        self.advanced_toggle = W.QCheckBox("Advanced options")
        root.addWidget(self.advanced_toggle)
        self.advanced_panel = W.QWidget()
        adv = self._advanced_form = W.QFormLayout(self.advanced_panel)
        adv.setContentsMargins(0, 4, 0, 0)
        adv.addRow("Validate with measurements", self.experimental_row)
        adv.addRow("Operating points", self.points)
        adv.addRow("Settling tolerance", self.tolerance)
        adv.addRow(self.return_sweep)
        adv.addRow("Curve for identification", self.branch)
        adv.addRow(self.gain)
        adv.addRow("Offline weights", self.count)
        adv.addRow("Live preview weights", self.preview_count)
        self.curve_preview = W.QTableWidget(0, 5)
        self.curve_preview.setHorizontalHeaderLabels(
            ("#", "Input (V)", "Output (V)", "Role", "Gain (V/V)")
        )
        self.curve_preview.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.curve_preview.setMaximumHeight(150)
        self.curve_preview.verticalHeader().hide()
        self.curve_preview.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
        adv.addRow(self.curve_preview)
        self.advanced_panel.setVisible(False)
        root.addWidget(self.advanced_panel)

        footer = W.QHBoxLayout()
        footer.addStretch()
        self.cancel_button = W.QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        self.apply_button = W.QPushButton("Apply")
        self.apply_button.setObjectName("start_button")
        self.apply_button.setDefault(True)
        self.apply_button.clicked.connect(self.accept)
        footer.addWidget(self.cancel_button)
        footer.addWidget(self.apply_button)
        root.addLayout(footer)

        self.advanced_toggle.toggled.connect(self._toggle_advanced)
        self.source.currentIndexChanged.connect(self.refresh)
        self.method.currentIndexChanged.connect(self.refresh)
        self.gain.toggled.connect(lambda checked: self.count.setValue(21 if checked else 10))
        self.return_sweep.toggled.connect(self.branch.setEnabled)
        self.file.editingFinished.connect(self._preview)
        self.coefficients.editingFinished.connect(self._preview)
        for field in (self.low, self.high, self.points):
            field.valueChanged.connect(self._preview)
        self.branch.setEnabled(False)
        self._auto_hold = (
            setup.sweep.auto_hold if (setup is not None and setup.sweep is not None) else True
        )
        self._sweep_state = None
        self._previous_source = None
        if setup is not None and setup.sweep is not None:
            self._apply_sweep_fields(setup.sweep)
            self._sweep_state = self._capture_sweep_fields()
        if setup is not None and setup.curve is not None:
            self.source.insertItem(0, f"Reuse {setup.curve.source.lower()} points", "stored")
            self.source.setCurrentIndex(0)
        elif allow_sweep and (setup is None or setup.sweep is not None):
            self.source.setCurrentIndex(self.source.findData("sweep"))
        if setup is not None:
            self.method.setCurrentIndex(self.method.findData(setup.method))
            self.gain.setChecked(setup.gain)
            self.count.setValue(setup.count)
            self.preview_count.setValue(setup.preview_count)
        self.refresh()
        style_dialog(self)

    def _apply_sweep_fields(self, sweep):
        self.low.setValue(sweep.low)
        self.high.setValue(sweep.high)
        self.points.setValue(sweep.points)
        self.minimum_hold.setValue(sweep.min_hold)
        self.maximum_hold.setValue(sweep.max_hold)
        self.tolerance.setValue(sweep.tolerance)
        self.return_sweep.setChecked(sweep.return_sweep)
        self.branch.setCurrentIndex(self.branch.findData(sweep.branch))

    def _capture_sweep_fields(self):
        return (
            self.low.value(),
            self.high.value(),
            self.points.value(),
            self.minimum_hold.value(),
            self.maximum_hold.value(),
            self.tolerance.value(),
            self.return_sweep.isChecked(),
            self.branch.currentData(),
        )

    def _restore_sweep_fields(self, state):
        low, high, points, min_hold, max_hold, tolerance, return_sweep, branch = state
        for widget in (
            self.low,
            self.high,
            self.points,
            self.minimum_hold,
            self.maximum_hold,
            self.tolerance,
            self.return_sweep,
            self.branch,
        ):
            widget.blockSignals(True)
        try:
            self.low.setValue(low)
            self.high.setValue(high)
            self.points.setValue(points)
            self.minimum_hold.setValue(min_hold)
            self.maximum_hold.setValue(max_hold)
            self.tolerance.setValue(tolerance)
            self.return_sweep.setChecked(return_sweep)
            self.branch.setCurrentIndex(self.branch.findData(branch))
            self.branch.setEnabled(return_sweep)
        finally:
            for widget in (
                self.low,
                self.high,
                self.points,
                self.minimum_hold,
                self.maximum_hold,
                self.tolerance,
                self.return_sweep,
                self.branch,
            ):
                widget.blockSignals(False)

    def _validated_points(self, source):
        max_points = 61 if source == "sweep" else 101
        text = self.points.lineEdit().text().strip()
        try:
            count = int(text)
        except ValueError as exc:
            raise ValueError(
                f"Operating points must be an integer between 4 and {max_points}."
            ) from exc
        if not 4 <= count <= max_points:
            raise ValueError(f"Operating points must be between 4 and {max_points}.")
        return count

    def _toggle_advanced(self, checked):
        self.advanced_panel.setVisible(checked)
        self.adjustSize()

    def _browse(self, field):
        name, _ = W.QFileDialog.getOpenFileName(
            self, "Static operating points", "", "Static points (*.csv *.dat *.txt)"
        )
        if name:
            field.setText(name)
            self._preview()

    def _clear_experiment(self):
        self._retained_experiment = None
        self.experimental_file.clear()
        self.experimental_file.setPlaceholderText("Optional measured points")

    def refresh(self):
        source = self.source.currentData()
        if self._previous_source == "sweep" and source != "sweep":
            self._sweep_state = self._capture_sweep_fields()
        elif (
            source == "sweep" and self._previous_source != "sweep" and self._sweep_state is not None
        ):
            self._restore_sweep_fields(self._sweep_state)
        self._previous_source = source
        self._main_form.setRowVisible(self.file_row, source == "imported")
        self._main_form.setRowVisible(self.coefficients, source == "theoretical")
        self._main_form.setRowVisible(self.range_row, source in {"theoretical", "sweep"})
        theoretical = source == "theoretical" or (
            source == "stored" and self.setup.curve.source == "Theoretical"
        )
        self._advanced_form.setRowVisible(self.experimental_row, theoretical)
        self._advanced_form.setRowVisible(self.points, source in {"theoretical", "sweep"})
        for field in (self.tolerance, self.return_sweep, self.branch):
            self._advanced_form.setRowVisible(field, source == "sweep")
        self._advanced_form.setRowVisible(self.preview_count, self.allow_sweep)
        ails = self.method.currentData() == "ails" and source != "sweep"
        if not ails:
            self.gain.setChecked(False)
        self.gain.setEnabled(ails)
        self._preview()

    def _static_reference(self):
        source = self.source.currentData()
        sweep = None
        if source == "theoretical":
            points = self._validated_points(source)
            values = [float(text.strip()) for text in self.coefficients.text().split(",")]
            curve = StaticCurve.from_polynomial(values, self.low.value(), self.high.value(), points)
        elif source == "stored":
            curve = self.setup.curve
            sweep = self.setup.sweep
        elif source == "sweep":
            points = self._validated_points(source)
            if (
                self.low.value() >= self.high.value()
                or self.minimum_hold.value() >= self.maximum_hold.value()
            ):
                raise ValueError(
                    "Use increasing level limits and a maximum hold longer than the minimum."
                )
            branch = self.branch.currentData() if self.return_sweep.isChecked() else "ascending"
            sweep = StaticSweepSettings(
                self.low.value(),
                self.high.value(),
                points,
                self.minimum_hold.value(),
                self.maximum_hold.value(),
                self.tolerance.value(),
                self.return_sweep.isChecked(),
                branch,
                auto_hold=self._auto_hold,
            )
            curve = None
        else:
            if not self.file.text().strip():
                raise ValueError("Choose a file with measured static points.")
            curve = StaticCurve.from_file(self.file.text().strip())
        return curve, sweep

    def _preview(self):
        self.curve_preview.clearContents()
        self.curve_preview.setRowCount(0)
        try:
            curve, sweep = self._static_reference()
        except ValueError as exc:
            self.coverage.setText(str(exc))
            self.curve_preview.hide()
            return
        bounds = ParetoSetup(curve=curve, sweep=sweep).input_range(arduino=self.arduino)
        report = static_range_issue(bounds, self.excitation_range)
        n_pts = len(curve.samples) if curve is not None else sweep.points
        static = f"{n_pts} operating points · {bounds[0]:g}–{bounds[1]:g} V"
        if self.excitation_range is not None and report is None:
            low, high = self.excitation_range
            static += f" · covers excitation ({low:g}–{high:g} V)"
        if self.method.currentData() == "merr":
            static += " · MERR interpolates static training points to match dynamic samples"
        self.coverage.setText(report or static)
        self.curve_preview.setVisible(curve is not None)
        if curve is None:
            return
        _, held_out = curve.indices()
        validation = set(held_out.tolist())
        self.curve_preview.setColumnHidden(4, not curve.has_gain)
        self.curve_preview.setRowCount(len(curve.samples))
        for row, (command, response, *gain) in enumerate(curve.samples):
            values = (
                str(row + 1),
                f"{command:.8g}",
                f"{response:.8g}",
                "Validation" if row in validation else "Training",
                *(f"{value:.8g}" for value in gain),
            )
            for column, value in enumerate(values):
                self.curve_preview.setItem(row, column, W.QTableWidgetItem(value))

    def settings(self):
        curve, sweep = self._static_reference()
        experimental = None
        if curve is not None and curve.source == "Theoretical":
            name = self.experimental_file.text().strip()
            experimental = StaticCurve.from_file(name) if name else self._retained_experiment
        candidate = ParetoSetup(
            curve,
            self.method.currentData(),
            self.count.value(),
            self.gain.isChecked(),
            self.preview_count.value(),
            sweep,
            experimental,
        )
        if candidate.gain and (curve is None or not curve.has_gain):
            raise ValueError(
                "The static gain objective requires a third column or a theoretical derivative."
            )
        _ = candidate.weights
        _ = candidate.theory_agreement
        return candidate

    def accept(self):
        try:
            self.selected_setup = self.settings()
        except ValueError as exc:
            self.note.setText(str(exc))
            self.note.show()
        else:
            self.note.hide()
            super().accept()


class ParetoPlot(W.QWidget):
    selectedChanged = C.Signal(int)

    def __init__(self, parent=None, *, compact=False):
        super().__init__(parent)
        self.result = self.selected = self.record = self.curve = None
        self.compact = compact
        self.views = self.table = None
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.projection = W.QComboBox()
        self.projection.addItem("Dynamic / static", (0, 1))
        self.projection.addItem("Dynamic / gain", (0, 2))
        self.projection.addItem("Static / gain", (1, 2))
        self.projection.currentIndexChanged.connect(self._draw_front)
        self.projection.hide()
        self.front_plot = RealtimePlotWidget()
        panel = self.front_plot.add_panel(
            "front", ylabel="Static MAE (V)", xlabel="Dynamic RRSE (validation)"
        )
        self.scatter = pg.ScatterPlotItem(size=12)
        self.scatter.sigClicked.connect(
            lambda item, spots, event: self.select(spots[0].data()) if spots else None
        )
        self.marker = pg.ScatterPlotItem(
            size=20, brush=pg.mkBrush(None), pen=pg.mkPen("#B16A00", width=2)
        )
        panel.addItem(self.marker)
        panel.addItem(self.scatter)
        self.summary = W.QLabel(wordWrap=True)
        self.diagnostics = W.QLabel(wordWrap=True)
        if compact:
            layout.addWidget(self.projection)
            self.front_plot.setMinimumHeight(220)
            layout.addWidget(self.front_plot, 1)
            layout.addWidget(self.summary)
            layout.addWidget(self.diagnostics)
            return

        self.views = W.QTabWidget()
        front_tab = W.QWidget()
        front_tab_layout = W.QVBoxLayout(front_tab)
        splitter = W.QSplitter(C.Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        left = W.QWidget()
        left_layout = W.QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(self.projection)
        left_layout.addWidget(self.front_plot, 1)
        shortcuts = W.QHBoxLayout()
        self.best_dynamic = W.QPushButton("Best dynamic", enabled=False)
        self.best_static = W.QPushButton("Best static", enabled=False)
        self.compromise = W.QPushButton("Suggested compromise", enabled=False)
        self.best_dynamic.clicked.connect(lambda: self.select(self.result.extremes["dynamic"]))
        self.best_static.clicked.connect(lambda: self.select(self.result.extremes["static"]))
        self.compromise.clicked.connect(lambda: self.select(self.result.suggestion))
        for button in (self.best_dynamic, self.best_static, self.compromise):
            shortcuts.addWidget(button)
        left_layout.addLayout(shortcuts)
        splitter.addWidget(left)

        self.table = W.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ("Model", "Weights", "Terms", "Dynamic RRSE (val)", "Static MAE (val, V)")
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, W.QHeaderView.Stretch)
        for col in range(1, 5):
            header.setSectionResizeMode(col, W.QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        self.table.currentCellChanged.connect(lambda row, *_: self.select(row))
        splitter.addWidget(self.table)
        splitter.setStretchFactor(0, 11)
        splitter.setStretchFactor(1, 9)
        splitter.setSizes([600, 460])
        front_tab_layout.addWidget(splitter, 1)
        self.views.addTab(front_tab, "01 Pareto front (validation)")

        fit_tab = W.QWidget()
        fit_tab_layout = W.QVBoxLayout(fit_tab)
        self.details = details = RealtimePlotWidget()
        details.add_panel(
            "dynamic",
            title="Dynamic fit — validation data",
            ylabel="Output (V)",
            xlabel="Experiment time (s)",
        )
        details.add_panel(
            "static",
            title="Static curve fit — operating points",
            ylabel="Output (V)",
            xlabel="Constant input (V)",
        )
        self.observed_dynamic = details.add_curve(
            "dynamic", "observed_d", label="Measured (validation)"
        )
        self.dynamic_curve = details.add_curve(
            "dynamic", "model_d", label="Free-run forecast", dashed=True
        )
        self.observed_static = details.add_curve("static", "observed_s", label="Static reference")
        self.static_curve = details.add_curve(
            "static", "model_s", label="Model equilibria", dashed=True
        )
        fit_tab_layout.addWidget(details, 1)
        fit_tab_layout.addWidget(self.diagnostics)
        self.views.addTab(fit_tab, "02 Model fit (validation)")

        layout.addWidget(self.views, 1)
        layout.addWidget(self.summary)

    def add_experimental_curve(self, experimental):
        curve = self.details.add_curve(
            "static", "experimental", label="Independent measured points"
        )
        curve.setData(*experimental.samples[:, :2].T, pen=None, symbol="o", symbolSize=6)

    def publish(self, result, record, curve):
        self.result, self.record, self.curve = result, record, curve
        self.selected = None
        gains = len(result.points[0].objectives) == 3
        self.projection.setVisible(gains)
        if not gains:
            self.projection.setCurrentIndex(0)
        if self.table is not None:
            for button in (self.best_dynamic, self.best_static, self.compromise):
                button.setEnabled(True)
            self.table.setColumnCount(6 if gains else 5)
            if gains:
                self.table.setHorizontalHeaderItem(5, W.QTableWidgetItem("Gain MAE"))
                self.table.horizontalHeader().setSectionResizeMode(
                    5, W.QHeaderView.ResizeToContents
                )
            with C.QSignalBlocker(self.table):
                self.table.setRowCount(len(result.points))
                for row, point in enumerate(result.points):
                    weights = " / ".join(f"{w:.2g}" for w in point.candidate.weights) or "—"
                    method = self._name(row)
                    text = (
                        method,
                        weights,
                        str(point.candidate.model.n_terms),
                        *(f"{metric:.5g}" for metric in point.objectives),
                    )
                    for col, value in enumerate(text):
                        self.table.setItem(row, col, W.QTableWidgetItem(value))
        self._draw_front()
        self.select(result.suggestion)

    def _name(self, row):
        point = self.result.points[row]
        name = (
            "FROLS/AIC reference"
            if point.candidate.method == "reference"
            else point.candidate.method.upper()
        )
        labels = ["Pareto"] if row in self.result.front else []
        labels.extend(
            f"Best {name}" for name, index in self.result.extremes.items() if index == row
        )
        return " · ".join([name, *labels])

    def _draw_front(self):
        if self.result is None:
            return
        axes = (
            "Dynamic RRSE (validation)",
            "Static MAE (validation, V)",
            "Gain MAE (validation, V/V)",
        )
        x, y = self.projection.currentData()
        panel = self.front_plot.panel("front")
        panel.setLabel("bottom", axes[x])
        panel.setLabel("left", axes[y])
        extremes = self.result.extremes

        def symbol(index, point):
            if index == extremes["dynamic"] == extremes["static"]:
                return "star"
            if index == extremes["dynamic"]:
                return "t"
            if index == extremes["static"]:
                return "s"
            return "d" if point.candidate.method == "reference" else "o"

        self.scatter.setData(
            [
                dict(
                    pos=(point.objectives[x], point.objectives[y]),
                    data=index,
                    brush=pg.mkBrush("#007574" if index in self.result.front else "#899BAA"),
                    symbol=symbol(index, point),
                    size=16 if index in extremes.values() else 12,
                )
                for index, point in enumerate(self.result.points)
            ]
        )
        self._mark_selection()

    def _mark_selection(self):
        if self.selected is None:
            self.marker.setData([])
            return
        axes = self.projection.currentData()
        scores = self.result.points[self.selected].objectives
        self.marker.setData([scores[axes[0]]], [scores[axes[1]]])

    def select(self, row):
        if (
            self.result is None
            or row is None
            or not 0 <= row < len(self.result.points)
            or row == self.selected
        ):
            return
        self.selected = row
        point, interval = self.result.points[row], self.result.validation
        if self.table is not None:
            with C.QSignalBlocker(self.table):
                self.table.setCurrentCell(row, 0)
            self.observed_dynamic.setData(
                self.record.time[interval], self.record.response[interval]
            )
            self.dynamic_curve.setData(self.record.time[interval], point.dynamic_prediction)
            self.observed_static.setData(self.curve.samples[:, 0], self.curve.samples[:, 1])
            self.static_curve.setData(self.curve.samples[:, 0], point.static_prediction)
        weights = " / ".join(f"{w:.3g}" for w in point.candidate.weights)
        equivalents = len(point.equivalent_weights)
        self.summary.setText(
            f"{self._name(row)} · {point.candidate.model.n_terms} terms · "
            f"Dynamic RRSE (val) {point.objectives[0]:.4g} · Static MAE {point.objectives[1]:.4g} V"
            + (f" · Weights {weights}" if weights else "")
            + (f" · {equivalents} equivalent candidates" if equivalents > 1 else "")
        )
        stability = point.equilibrium_stability
        diagnosed = f"Local stability · {len(stability)}/{len(self.curve.samples)} operating points"
        no_recursion = stability.count("no_output_dynamics")
        if no_recursion:
            diagnosed += f" · {no_recursion} without output dynamics"
        if not self.compact:
            diagnosed += f"\nStatic training MAE {point.static_training_mae:.5g} V"
            if point.training_costs:
                costs = " · ".join(
                    f"{label} {value:.5g}"
                    for label, value in zip(
                        ("dynamic", "static function", "static gain"), point.training_costs
                    )
                )
                diagnosed += f"\nAILS Training SSE · {costs}"
        self.diagnostics.setText(diagnosed)
        self._mark_selection()
        self.selectedChanged.emit(row)


class ParetoAnalysisWindow(W.QDialog):
    def __init__(self, experiment, record, setup, *, previously_seen, settings=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PYDAQ — Multiobjective identification")
        self.resize(1100, 700)
        self.experiment, self.record, self.setup = experiment, record, setup
        draft = experiment._comparison_settings(None) if settings is None else settings
        self.settings = pareto_settings(draft, setup.method)
        self.previously_seen = previously_seen or getattr(experiment, "_offline_seen", False)
        self.result = self.selected_model = self.tested_index = self.result_test = None
        self.future = self.work_type = self.partitions = self.structure = None
        self._fitting_setup = None
        self.cancelled = Event()
        self.progress = None
        self.timer = C.QTimer(self, interval=100)
        self.timer.timeout.connect(self._collect)
        layout = W.QVBoxLayout(self)
        layout.addWidget(
            W.QLabel(
                f"{setup.curve.source} static curve · "
                + (
                    "Exploratory recording"
                    if self.previously_seen
                    else "Independent test reserved until model selection"
                )
            )
        )
        if getattr(getattr(experiment, "ni_timing", None), "simulated", False):
            layout.addWidget(
                W.QLabel(
                    "Simulated NI-DAQ · The measured signal may be independent of the applied "
                    "input. Verify the input–output response before interpreting the model.",
                    wordWrap=True,
                )
            )
        self.theory_check = W.QLabel(wordWrap=True)
        if agreement := setup.theory_agreement:
            self.theory_check.setText(
                f"Theory vs experiment · RMSE {agreement.rmse:.5g} V · "
                f"Bias (theory − measured) {agreement.bias:.5g} V · "
                f"{agreement.samples} measured points"
            )
            layout.addWidget(self.theory_check)
        split = W.QHBoxLayout()
        self.train = W.QSpinBox(minimum=1, maximum=98, value=60, suffix="%")
        self.validate = W.QSpinBox(minimum=1, maximum=98, value=20, suffix="%")
        for name, field in (("Training", self.train), ("Validation", self.validate)):
            split.addWidget(W.QLabel(name))
            split.addWidget(field)
            field.valueChanged.connect(self._partition_plan)
        self.test_share = W.QLabel()
        split.addWidget(self.test_share)
        split.addStretch()
        self.run = W.QPushButton("Build Pareto front")
        self.run.clicked.connect(self._start)
        split.addWidget(self.run)
        layout.addLayout(split)
        self.status = W.QLabel(wordWrap=True)
        layout.addWidget(self.status)
        self.plot = ParetoPlot()
        if setup.experimental_curve is not None:
            self.plot.add_experimental_curve(setup.experimental_curve)

        # Third tab: independent test evaluation revealed only after model confirmation
        self.test_tab = W.QWidget()
        test_layout = W.QVBoxLayout(self.test_tab)
        test_bar = W.QHBoxLayout()
        self.test_notice = W.QLabel(
            "Independent test data was already used during live exploration."
            if previously_seen
            else "Independent test data is reserved until you confirm the selected model.",
            wordWrap=True,
        )
        self.test_button = W.QPushButton("Evaluate on test set")
        self.test_button.setToolTip(
            "Confirm the selected model and evaluate it on the reserved test data."
        )
        self.test_button.clicked.connect(self._test)
        test_bar.addWidget(self.test_notice, 1)
        test_bar.addWidget(self.test_button)
        test_layout.addLayout(test_bar)
        self.test_label = W.QLabel(wordWrap=True)
        test_layout.addWidget(self.test_label)
        self.test_plot = RealtimePlotWidget()
        self.test_plot.add_panel(
            "test",
            title="Dynamic fit — independent test data",
            ylabel="Output (V)",
            xlabel="Experiment time (s)",
        )
        self.test_plot.add_panel(
            "static",
            title="Static curve fit — operating points",
            ylabel="Output (V)",
            xlabel="Constant input (V)",
        )
        self.test_observed = self.test_plot.add_curve("test", "observed_t", label="Measured (test)")
        self.test_forecast = self.test_plot.add_curve(
            "test", "model_t", label="Free-run forecast (test)", dashed=True
        )
        self.test_static_observed = self.test_plot.add_curve(
            "static", "observed_ts", label="Static reference"
        )
        self.test_static_forecast = self.test_plot.add_curve(
            "static", "model_ts", label="Model equilibria", dashed=True
        )
        if setup.experimental_curve is not None:
            exp_curve = self.test_plot.add_curve(
                "static", "experimental_t", label="Independent measured points"
            )
            exp_curve.setData(
                *setup.experimental_curve.samples[:, :2].T, pen=None, symbol="o", symbolSize=6
            )
        self.test_plot.hide()
        test_layout.addWidget(self.test_plot, 1)
        self.test_diagnostics = W.QLabel(wordWrap=True)
        self.test_diagnostics.hide()
        test_layout.addWidget(self.test_diagnostics)
        test_layout.addStretch(0)
        self.plot.views.addTab(self.test_tab, "03 Model test")

        layout.addWidget(self.plot, 1)
        actions = W.QHBoxLayout()
        self.refine = W.QPushButton("Refine with AILS")
        self.refine.clicked.connect(self._refine)
        self.inspect = W.QPushButton("Equation and residuals…")
        self.inspect.clicked.connect(self._inspect)
        self.export_button = W.QPushButton("Export…")
        export_menu = W.QMenu(self.export_button)
        self.save = export_menu.addAction("Save model (.syspy)…", self._save)
        self.report = export_menu.addAction("Export Pareto report (.json)…", self._report)
        self.export_button.setMenu(export_menu)
        self.close_button = W.QPushButton("Close")
        self.close_button.clicked.connect(self._close)
        for action in (self.refine, self.inspect, self.export_button):
            actions.addWidget(action)
        actions.addStretch()
        actions.addWidget(self.close_button)
        layout.addLayout(actions)
        self.plot.selectedChanged.connect(self._on_selection_changed)
        self._partition_plan()
        self._buttons()
        style_dialog(self)

    def _partition_plan(self):
        train = self.train.value()
        valid = self.validate.value()
        test = 100 - train - valid
        self.test_share.setText(f"Test {test}%")
        self.shares = train, valid, test
        lag = max(self.settings.get("inp_lag", 3), self.settings.get("out_lag", 3))
        try:
            self.partitions = offline_partition(self.record, self.shares, lag=lag, check_data=False)
        except ValueError as exc:
            self.partitions = None
            self.status.setText(str(exc))
        else:
            counts = self.partitions.counts
            text = (
                f"{counts[0]} training / {counts[1]} validation / {counts[2]} test samples · "
                f"{self.setup.count} weight combinations"
            )
            if self.setup.method == "merr":
                n_static = len(self.setup.curve.indices()[0])
                if n_static < counts[0]:
                    text += f" · {n_static} static → {counts[0]} dynamic (interpolated)"
            self.status.setText(text)
        self.run.setEnabled(
            self.partitions is not None and self.future is None and self.tested_index is None
        )

    def _on_selection_changed(self, *_):
        self._sync_selected_model()
        self._buttons()

    def _sync_selected_model(self):
        if self.result is None:
            return
        index = self.tested_index if self.tested_index is not None else self.plot.selected
        if index is not None and 0 <= index < len(self.result.points):
            self.selected_model = self.result.points[index].candidate.model

    def _buttons(self, *_):
        busy = self.future is not None
        available = self.result is not None and not busy and self.plot.selected is not None
        for control in (self.inspect, self.export_button, self.save, self.report):
            control.setEnabled(available)
        self.test_button.setVisible(not self.previously_seen)
        self.test_button.setEnabled(
            available and self.tested_index is None and not self.previously_seen
        )
        self.refine.setVisible(self.setup.method == "merr")
        self.refine.setEnabled(
            available and self.setup.method == "merr" and self.tested_index is None
        )
        self.run.setEnabled(not busy and self.partitions is not None and self.tested_index is None)
        self.train.setEnabled(not busy and self.result is None)
        self.validate.setEnabled(not busy and self.result is None)

    def _work(self, kind, function):
        self.cancelled.clear()
        self.progress = None
        self.work_type = kind
        executor = ThreadPoolExecutor(max_workers=1)
        self.future = executor.submit(function)
        executor.shutdown(wait=False)
        self.close_button.setText("Cancel")
        self.timer.start()
        self._buttons()

    def _start(self):
        if self.partitions is None:
            return
        setup = self._fitting_setup or self.setup
        self.status.setText("Checking chronological partitions…")
        lag = self.partitions.lag

        def progress(done, total, detail):
            self.progress = (done, total, detail)

        def fit():
            parts = offline_partition(self.record, self.shares, lag=lag)
            family = evaluate_family(
                self.experiment,
                self.record,
                parts.training,
                parts.validation_score,
                setup.curve,
                setup.method,
                setup.weights,
                settings=self.settings,
                structure=self.structure,
                cancelled=self.cancelled.is_set,
                progress=progress,
            )
            return family, parts, setup

        self._work("family", fit)

    def _collect(self):
        if self.progress is not None and not self.cancelled.is_set():
            done, total, phase = self.progress
            self.status.setText(f"{phase} · {done} / {total}")
        if not self.future.done():
            return
        self.timer.stop()
        job, self.future = self.future, None
        self._fitting_setup = None
        self.close_button.setText("Close")
        self.close_button.setEnabled(True)
        try:
            value = job.result()
            if self.cancelled.is_set():
                raise SearchCancelled()
        except SearchCancelled:
            self.status.setText("Cancelled. The previous Pareto front is still available.")
        except Exception as exc:
            if self.work_type == "test":
                self.test_label.setText(
                    f"Reserved test unavailable for model {self.tested_index + 1} · {exc}"
                )
            else:
                self.status.setText(str(exc))
        else:
            if self.work_type == "test":
                rrse, predicted = value
                self.result_test = rrse
                interval = self.partitions.test_score
                observed = np.asarray(self.record.response[interval], dtype=float)
                pred = np.asarray(predicted, dtype=float).ravel()
                err = observed - pred
                rmse = float(np.sqrt(np.mean(err**2)))
                mae = float(np.mean(np.abs(err)))
                ss_tot = float(np.sum((observed - np.mean(observed)) ** 2))
                r2 = 1.0 - float(np.sum(err**2)) / ss_tot if ss_tot > 0 else float("nan")
                self.test_label.setText(
                    f"Reserved test RRSE {rrse:.5g} · RMSE {rmse:.5g} V · MAE {mae:.5g} V · "
                    f"R² {r2:.5g} · Model {self.tested_index + 1} · {len(pred)} scored samples"
                )
                self.test_notice.setText(
                    f"Independent test completed for model {self.tested_index + 1}."
                )
                self.test_observed.setData(self.record.time[interval], observed)
                self.test_forecast.setData(self.record.time[interval], pred)
                tested_point = self.result.points[self.tested_index]
                self.test_static_observed.setData(
                    self.setup.curve.samples[:, 0], self.setup.curve.samples[:, 1]
                )
                self.test_static_forecast.setData(
                    self.setup.curve.samples[:, 0], tested_point.static_prediction
                )
                self.test_diagnostics.setText(
                    f"Local stability · {len(tested_point.equilibrium_stability)}/{len(self.setup.curve.samples)} "
                    f"operating points · Static MAE (val) {tested_point.objectives[1]:.4g} V"
                )
                self.test_plot.show()
                self.test_diagnostics.show()
                self.plot.views.setCurrentWidget(self.test_tab)
                self._sync_selected_model()
            else:
                self.result, self.partitions, self.setup = value
                self.plot.publish(self.result, self.record, self.setup.curve)
                self._sync_selected_model()
                self.status.setText(
                    f"{len(self.result.points)} distinct validated models · "
                    f"{len(self.result.front)} Pareto models · {len(self.result.rejected)} rejected"
                )
                if self.result.rejected:
                    self.status.setToolTip(
                        "\n".join(
                            f"{weights} · {reason}" for weights, reason in self.result.rejected
                        )
                    )
        self._buttons()

    def _refine(self):
        self.structure = self.result.points[self.plot.selected].candidate.model
        self._fitting_setup = replace(self.setup, method="ails")
        self._start()

    def _test(self):
        if self.result is None or self.tested_index is not None or self.previously_seen:
            return
        self.tested_index = self.plot.selected
        self._sync_selected_model()
        self.experiment._offline_seen = True
        selected = self.result.points[self.tested_index]
        self.test_label.setText(f"Scoring the reserved test for model {self.tested_index + 1}…")
        self._work(
            "test", partial(score_selected_model, self.record, self.partitions.test_score, selected)
        )

    def _inspect(self):
        from sysidentpy.model_structure_selection import MERR

        point = self.result.points[self.plot.selected]
        model = point.candidate.model
        record = replace(
            self.record,
            start=self.partitions.training.start,
            split=self.partitions.validation.start,
            end=self.partitions.validation.stop,
            validation_warmup=self.partitions.lag,
        )
        # AILS preserves the selected model's structure, including a refined MERR model.
        structure = "merr" if isinstance(model, MERR) else "frols"
        estimate = IdentificationFit(
            model,
            point.dynamic_prediction.reshape(-1, 1),
            point.objectives[0],
            structure,
            point.candidate.method,
        )
        settings = pareto_settings(self.settings, structure)
        settings["information_criterion"] = model.info_criteria
        self.experiment._configured_model(settings)._show_identification(record, estimate)

    def _save(self):
        from ..system_identification import _save_fitted_model

        filename, _ = W.QFileDialog.getSaveFileName(
            self, "Save selected model", "", "SysIdentPy model (*.syspy)"
        )
        if filename:
            try:
                _save_fitted_model(
                    self.result.points[self.plot.selected].candidate.model,
                    Path(filename).with_suffix(".syspy"),
                )
            except (OSError, ValueError) as exc:
                self.status.setText(str(exc))

    def _report(self):
        filename, _ = W.QFileDialog.getSaveFileName(
            self, "Export Pareto family", "", "JSON (*.json)"
        )
        if not filename:
            return
        rows = [
            dict(
                method=entry.candidate.method,
                weights=entry.equivalent_weights,
                costs=entry.objectives,
                training_costs=entry.training_costs,
                static_training_mae=entry.static_training_mae,
                equilibrium_stability=entry.equilibrium_stability,
                terms=entry.candidate.model.final_model.tolist(),
                coefficients=entry.candidate.model.theta.ravel().tolist(),
            )
            for entry in self.result.points
        ]
        partitions = {
            name: [self.record.offset + region.start, self.record.offset + region.stop]
            for name in ("training", "validation", "test", "test_score", "validation_score")
            for region in (getattr(self.partitions, name),)
        }
        report = dict(
            schema="pydaq-pareto-v1",
            sysidentpy=version("sysidentpy"),
            exploratory=self.previously_seen,
            static_source=self.setup.curve.source,
            static_description=self.setup.curve.description,
            static_points=self.setup.curve.samples.tolist(),
            validation_static=self.result.static_indices.tolist(),
            method=self.setup.method,
            settings=self.settings,
            partitions=partitions,
            front=self.result.front,
            extremes=self.result.extremes,
            models=rows,
            rejected=self.result.rejected,
            tested_index=self.tested_index,
            test_rrse=self.result_test,
        )
        if agreement := self.setup.theory_agreement:
            report["theory_check"] = dict(
                asdict(agreement),
                source=self.setup.experimental_curve.description,
                points=self.setup.experimental_curve.samples.tolist(),
            )
        try:
            save_search_report(filename, report)
        except (OSError, TypeError, ValueError) as exc:
            self.status.setText(str(exc))

    def _close(self):
        if self.future is not None:
            self.reject()
            return
        self._sync_selected_model()
        if self.selected_model is not None:
            self.accept()
        else:
            super().reject()

    def reject(self):
        if self.future is not None:
            self.cancelled.set()
            self.close_button.setEnabled(False)
            self.status.setText("Cancelling…")
            return
        super().reject()


def configure_pareto(
    setup=None, parent=None, *, allow_sweep=True, excitation_range=None, arduino=False
):
    dialog = ParetoConfigDialog(
        setup, parent, allow_sweep=allow_sweep, excitation_range=excitation_range, arduino=arduino
    )
    return dialog.selected_setup if dialog.exec() else None


def run_workbench_static_sweep(form):
    from ..system_identification import SystemIdentification
    from .gui_helpers import check_ni_inputs, show_error

    arduino = not hasattr(form, "terminal_config_combo")
    ai, ao = form.ai_channel_combo.currentText(), form.ao_channel_combo.currentText()
    try:
        if not ai or not ao:
            raise ValueError("Choose both an input and an output channel.")
        if arduino:
            port = form.device_combo.currentData()
            if not port:
                raise ValueError("Choose an Arduino port.")
            device = dict(
                device="Arduino",
                com=port,
                ai_channels=[ai],
                ao_channels=[ao],
                adc_profile=form.adc_profile.currentData(),
            )
        else:
            terminal = form.terminal_config_combo.currentText()
            check_ni_inputs([ai], terminal)
            name, output = ao.split("/", 1)
            device = dict(
                device=name,
                ai_channels=[ai.rsplit("/", 1)[-1]],
                ao_channels=[output],
                terminal=terminal,
            )
        experiment = SystemIdentification(
            ts=form.Ts_in.value(),
            session_duration=form.sesh_dur_in.value(),
            save=form.yes_save_radio.isChecked(),
            **device,
        )
        experiment.path = form.path_line_edit.text().strip()
        if experiment.save and not experiment.path:
            raise ValueError("Select a save folder or turn off saving.")
        if not arduino and not experiment._check_nidaq_availability():
            return
        setup = measure_static_curve(
            experiment, "arduino" if arduino else "nidaq", form.pareto_setup, standalone=True
        )
    except (ValueError, OSError) as exc:
        show_error(str(exc))
        return
    if setup is not None:
        form.pareto_setup = setup
        form.multiobjective.setToolTip(f"{setup.method.upper()} · {setup.source} static curve")
    elif experiment.identification_error:
        show_error(experiment.identification_error)


def _resolve_sweep_settings(experiment, board, sweep_settings):
    """Auto-tune static sweep hold times from a measured step settling time when enabled."""
    if not getattr(sweep_settings, "auto_hold", False):
        return sweep_settings
    arduino = board == "arduino"
    period = round(experiment.ts * 1e6) / 1e6 if arduino else experiment.ts
    selection = getattr(experiment, "prbs_selection", None)
    settling = getattr(selection, "settling_time", None)
    if settling is not None and np.isfinite(settling) and settling > 0:
        return sweep_settings.with_settling_time(settling, period)
    probe_fn = getattr(experiment, "_probe_step_settling_time", None)
    if probe_fn is not None:
        measured = probe_fn(
            period, arduino=arduino, low=sweep_settings.low, high=sweep_settings.high
        )
        if measured is not None and np.isfinite(measured) and measured > 0:
            return sweep_settings.with_settling_time(measured, period)
    return sweep_settings


def measure_static_curve(experiment, board, setup, *, standalone=False):
    arduino = board == "arduino"
    period = round(experiment.ts * 1e6) / 1e6 if arduino else experiment.ts
    sweep_settings = _resolve_sweep_settings(experiment, board, setup.sweep)
    sweep = sweep_settings.plan(period, arduino=arduino)
    dialog = W.QDialog()
    dialog.setWindowTitle("PYDAQ — Static operating points")
    dialog.resize(700, 425)
    layout = W.QVBoxLayout(dialog)
    status = W.QLabel(wordWrap=True)
    layout.addWidget(status)
    plot = RealtimePlotWidget()
    plot.add_panel("sweep", ylabel="Voltage (V)", xlabel="Time (s)")
    if arduino:
        plot.add_pwm_axis("sweep")
    plot.add_curve("sweep", "inp", label="Applied input", step_mode=True)
    plot.add_curve("sweep", "out", label="Measured output")
    layout.addWidget(plot, 1)
    cancel = W.QPushButton("Cancel static sweep")
    cancel.clicked.connect(dialog.reject)
    layout.addWidget(cancel)
    style_dialog(dialog)
    dialog.show()
    with LiveHistory() as history:
        tick = 0.0

        def update(session):
            nonlocal tick
            W.QApplication.processEvents()
            if not dialog.isVisible():
                session.request_stop()
                return
            now = monotonic()
            if now - tick < 0.15:
                return
            tick = now
            following = "" if standalone else "After the sweep, identification starts. "
            status.setText(
                f"{following}Waiting at {sweep.current:g} V · "
                f"{len(sweep.points)} of {len(sweep.levels)} stable points."
            )
            stride = max(1, (history.count + 1499) // 1500)
            time, data, write_times = history.snapshot_with_write_times(slice(None, None, stride))
            if len(time) and np.any(np.isfinite(write_times)):
                # Align held input transitions to the preceding sample clock for causal plotting only.
                inp_time, inp_values = align_held_input_for_plot(time, data["inp"], write_times)
                plot.update_curve("inp", inp_time, inp_values)
            else:
                plot.update_curve("inp", time, data["inp"])
            plot.update_curve("out", time, data["out"])

        try:
            experiment._run_live_acquisition(board, sweep, history, update)
        finally:
            dialog.close()
            dialog.deleteLater()
            W.QApplication.processEvents()
        if not sweep.done:
            experiment.identification_error = (
                experiment.identification_error or "The static sweep was cancelled."
            )
        if experiment.save:
            from ..utils.base import build_timing_summary, experiment_folder, save_timing_json

            if standalone:
                path = experiment_folder(experiment.path, "static_sweep")
                experiment.path = str(path)
                experiment.saved_path = path
            else:
                path = experiment._ensure_run_folder()
            time, data = history.snapshot()
            if getattr(experiment, "timing", None) is not None:
                experiment.timing.save(path)
            elif getattr(experiment, "ni_timing", None) is not None:
                experiment.ni_timing.save(path, time)
            else:
                save_timing_json(
                    path,
                    build_timing_summary(time, period, source="static sweep"),
                )
            report = dict(
                settings=asdict(sweep.settings),
                unit="V",
                period_s=period,
                complete=sweep.done and not experiment.identification_error,
                reason=experiment.identification_error,
                saturated_points=len(sweep.saturated_points),
                points=[asdict(point) for point in sweep.points],
            )
            save_timing_json(path, report, section="static_sweep")
            np.savetxt(path / "static_sweep.dat", np.column_stack((time, data["inp"], data["out"])))
            if sweep.done and not experiment.identification_error:
                np.savetxt(path / "static_curve_ascending.dat", sweep.curve("ascending").samples)
                if sweep.settings.return_sweep:
                    np.savetxt(
                        path / "static_curve_descending.dat", sweep.curve("descending").samples
                    )
    if experiment.identification_error:
        dialog.close()
        dialog.deleteLater()
        return None
    if not standalone:
        dialog.close()
        dialog.deleteLater()
        return replace(setup, curve=sweep.curve(sweep.settings.branch))

    layout.removeWidget(plot)
    plot.hide()
    measured = RealtimePlotWidget()
    measured.add_panel("static", ylabel="Steady output (V)", xlabel="Applied input (V)")
    branches = {"ascending": sweep.curve("ascending")}
    if sweep.settings.return_sweep:
        branches["descending"] = sweep.curve("descending")
    selection = W.QComboBox()
    symbols = {"ascending": "o", "descending": "s"}
    for name, curve in branches.items():
        item = measured.add_curve("static", name, label=name.capitalize())
        color = item.opts["pen"].color()
        item.setData(
            *curve.samples.T,
            pen=None,
            symbol=symbols.get(name, "o"),
            symbolSize=8,
            symbolPen=color,
            symbolBrush=color,
        )
        selection.addItem(name.capitalize(), name)
    selection.setCurrentIndex(selection.findData(sweep.settings.branch))
    layout.insertWidget(1, measured, 1)
    layout.insertWidget(2, selection)
    limit_note = (
        f" · {len(sweep.saturated_points)} at converter limit" if sweep.saturated_points else ""
    )
    status.setText(
        f"{len(sweep.points)} settled operating points{limit_note} · Choose the curve to reuse."
    )
    cancel.setText("Close")
    save = W.QPushButton("Save selected curve…")

    def save_curve():
        file, _ = W.QFileDialog.getSaveFileName(
            dialog, "Save selected static curve", "", "Static data (*.dat)"
        )
        if file:
            try:
                np.savetxt(
                    Path(file).with_suffix(".dat"), branches[selection.currentData()].samples
                )
            except OSError as exc:
                status.setText(str(exc))

    save.clicked.connect(save_curve)
    layout.addWidget(save)
    dialog.exec()
    return replace(setup, curve=branches[selection.currentData()])
