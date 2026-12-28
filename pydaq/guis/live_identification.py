"""Interactive controls and published model view for a continuous experiment."""

from dataclasses import replace
from functools import partial
from threading import Event
from time import monotonic

import pyqtgraph as pg
from PySide6 import QtCore
from PySide6 import QtWidgets as W

from ..utils.live_identification import LiveFitter, LiveHistory
from ..utils.live_pareto import fit_pareto_preview
from ..utils.multiobjective_identification import pareto_settings
from ..utils.prbs_design import identification_reserve
from .presentation import style_dialog
from .realtime_plot import RealtimePlotWidget
from .system_identification_settings_widget import SysIdentConfig_W


def _live_equation_html(experiment, model):
    """Format a fitted SysIdentPy model as a single compact HTML difference equation."""
    if not hasattr(model, "final_model") or not hasattr(model, "theta"):
        return ""
    try:
        import numpy as np
        from sysidentpy.basis_function import Fourier
        from sysidentpy.utils.display_results import results as format_results

        from ..system_identification import UNIVARIATE_SYMBOLS

        err = getattr(model, "err", None)
        if err is None:
            err = np.zeros(model.n_terms)
        rows = format_results(
            model.final_model, model.theta, err, model.n_terms, err_precision=8, dtype="sci"
        )
        basis = getattr(model, "basis_function", None)
        if isinstance(basis, Fourier):
            _, _, blocks = experiment._fourier_results(model, rows)
        elif getattr(basis, "label", type(basis).__name__) in UNIVARIATE_SYMBOLS:
            _, _, blocks = experiment._univariate_results(model, rows)
        else:
            _, blocks = experiment._model_equation([None, *rows])
        return " ".join(blocks)
    except Exception:
        return ""


class LiveIdentificationWindow(W.QDialog):
    def __init__(self, experiment, history, settings, percent, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PYDAQ — Live system identification")
        self.experiment, self.history, self.settings = experiment, history, settings
        from ..utils.static_identification import identification_units

        self.input_unit, self.output_unit = identification_units(experiment)
        self.resize(900, 650)
        self.stopping = False
        self.keep_model = False
        self.displayed = self._published = self._visible_time = None
        self._previous_rrse = None
        self._rrse_trend = ""
        self.setup = getattr(experiment, "pareto_setup", None)

        layout = W.QVBoxLayout(self)
        controls = W.QHBoxLayout()
        self.scope = W.QComboBox()
        self.scope.addItem("From the start", "all")
        self.scope.addItem("Last X samples", "last")
        self.samples = W.QSpinBox(
            minimum=10, maximum=2_000_000_000, value=200, keyboardTracking=False
        )
        self.percent = W.QSpinBox(
            minimum=1, maximum=99, value=int(percent), keyboardTracking=False, suffix="%"
        )
        self.cadence = W.QDoubleSpinBox(
            minimum=0.5, maximum=120, value=2, suffix=" s", keyboardTracking=False
        )
        for label, field in (
            ("Fit data", self.scope),
            ("X", self.samples),
            ("Validation", self.percent),
            ("Fit interval", self.cadence),
        ):
            caption = W.QLabel(label)
            caption.setBuddy(field)
            field.setAccessibleName(label)
            controls.addWidget(caption)
            controls.addWidget(field)
        self.scope.currentIndexChanged.connect(
            lambda: self.samples.setEnabled(self.scope.currentData() == "last")
        )
        self.samples.setEnabled(False)
        settings_button = W.QPushButton("Model settings…")
        settings_button.clicked.connect(self.edit)
        controls.addWidget(settings_button)
        layout.addLayout(controls)

        self.summary = W.QLabel("Waiting for samples")
        self.status = W.QLabel("Waiting for usable samples.", wordWrap=True)
        if plan := experiment.prbs_design:
            selection = experiment.prbs_selection
            layout.addWidget(
                W.QLabel(
                    f"Automatic PRBS · τ {selection.tau:.4g} s · "
                    f"Settling {selection.settling_time:.4g} s · {plan.bits} bits · "
                    f"{plan.samples_per_bit} samples per bit · "
                    f"{plan.period_samples * plan.sample_period:g} s per period"
                )
            )
        layout.addWidget(self.summary)
        self.equation_box = W.QFrame()
        self.equation_box.setObjectName("liveEquationBox")
        eq_layout = W.QHBoxLayout(self.equation_box)
        eq_layout.setContentsMargins(10, 5, 10, 5)
        eq_layout.addWidget(W.QLabel("<b>Live model</b>"))
        self.equation_label = W.QLabel("Waiting for a model…", wordWrap=True)
        self.equation_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        eq_layout.addWidget(self.equation_label, 1)
        layout.addWidget(self.equation_box)
        self.plot = RealtimePlotWidget(parent=self)
        panel = self.plot.add_panel("live", ylabel=f"Output ({self.output_unit})")
        input_panel = self.plot.add_panel(
            "input", ylabel=f"Input ({self.input_unit})", xlabel="Experiment time (s)"
        )
        input_panel.setXLink(panel)
        glw = self.plot.findChild(pg.GraphicsLayoutWidget)
        if glw is not None:
            glw.ci.layout.setRowStretchFactor(0, 7)
            glw.ci.layout.setRowStretchFactor(1, 3)
        self.plot.add_curve("live", "output", label="Measured output")
        self.plot.add_curve("live", "prediction", label="Free-run prediction", dashed=True)
        self.plot.add_curve("input", "input", label="Applied input", step_mode=True)
        self.validation_band = pg.LinearRegionItem(
            movable=False, brush=(37, 117, 193, 38), pen=None
        )
        self.split_line = pg.InfiniteLine(
            angle=90, movable=False, pen=pg.mkPen("#24598D", width=1.5, style=QtCore.Qt.DashLine)
        )
        self.input_split_line = pg.InfiniteLine(
            angle=90, movable=False, pen=pg.mkPen("#24598D", width=1, style=QtCore.Qt.DashLine)
        )
        for item in (self.validation_band, self.split_line):
            item.hide()
            panel.addItem(item, ignoreBounds=True)
        self.input_split_line.hide()
        input_panel.addItem(self.input_split_line, ignoreBounds=True)
        self.validation_label = pg.InfLineLabel(
            self.split_line, "Validation", position=0.92, color="#173653"
        )
        self.pareto_plot = None
        if self.setup is None:
            layout.addWidget(self.plot, 1)
        else:
            from .multiobjective_identification import ParetoPlot

            self.resize(1180, 680)
            views = W.QHBoxLayout()
            views.addWidget(self.plot, 3)
            column = W.QVBoxLayout()
            scope = "2 objectives live (gain offline)" if self.setup.gain else "2 objectives"
            column.addWidget(
                W.QLabel(
                    f"<b>Exploratory live Pareto</b> · {self.setup.method.upper()} · "
                    f"{self.setup.preview_count} weights · {scope} · {self.setup.source} static curve"
                )
            )
            column.addWidget(W.QLabel("Polynomial basis · least squares · FROLS/AIC reference"))
            self.pareto_plot = ParetoPlot(
                self, compact=True, input_unit=self.input_unit, output_unit=self.output_unit
            )
            self.pareto_plot.selectedChanged.connect(self._choose)
            column.addWidget(self.pareto_plot, 1)
            views.addLayout(column, 2)
            layout.addLayout(views, 1)

        actions = W.QHBoxLayout()
        actions.addWidget(self.status, 1)
        stop = W.QPushButton("Stop")
        stop.clicked.connect(lambda: self.stop(False))
        self.keep = W.QPushButton("Stop and keep model", enabled=False)
        self.keep.clicked.connect(lambda: self.stop(True))
        actions.addWidget(stop)
        actions.addWidget(self.keep)
        layout.addLayout(actions)
        style_dialog(self)
        self.equation_box.setStyleSheet(
            "#liveEquationBox { background: #EDF3F8; border: 1px solid #B6C6D4; border-radius: 4px; }"
        )

    def edit(self):
        from ..system_identification import ESTIMATORS

        dialog = SysIdentConfig_W(self, pareto=self.setup is not None)
        draft = {**self.settings, "perc_value": self.percent.value()}
        if self.setup is not None:
            draft = pareto_settings(draft, self.setup.method)
        dialog.load(draft, ESTIMATORS)
        for index in range(dialog.method.count()):
            if self.setup is None and dialog.method.itemData(index) not in {"frols", "aols"}:
                item = dialog.method.model().item(index)
                item.setEnabled(False)
                item.setToolTip("Available in fixed-duration identification and offline search.")
        if self.setup is not None:
            for field in (dialog.method, dialog.criterion, dialog.basis, dialog.estimation):
                field.setEnabled(False)
        if dialog.exec() and not self.stopping:
            self.settings = dialog.settings()
            self.percent.setValue(self.settings["perc_value"])

    def stop(self, keep):
        self.keep_model = keep
        self.stopping = True
        if self.experiment._session:
            self.experiment._session.request_stop()

    def reject(self):
        if not self.stopping:
            self.stop(True)
        super().reject()

    def _choose(self, index):
        """Show the point selected on the live front, kept until the next publication."""
        if self._published is None or not hasattr(self._published.fit, "result"):
            return
        self.displayed = replace(self._published, fit=self._published.fit.select(index))
        self._draw_model()

    def render(self, published, status, *, revision=None):
        if published is not None and published is not self._published:
            rrse = float(published.fit.rrse)
            if self._previous_rrse is None:
                self._rrse_trend = ""
            elif rrse < self._previous_rrse - 1e-6:
                self._rrse_trend = " (↓)"
            elif rrse > self._previous_rrse + 1e-6:
                self._rrse_trend = " (↑)"
            else:
                self._rrse_trend = " (=)"
            self._previous_rrse = rrse
            self._published = self.displayed = published
            if self.pareto_plot is not None and hasattr(published.fit, "result"):
                self.pareto_plot.publish(published.fit.result, published.record, self.setup.curve)
        published = self.displayed
        count = self.history.count
        if self.scope.currentData() == "last":
            begin = max(0, count - self.samples.value())
        else:
            begin = published.record.offset if published else max(0, count - 2000)
        stride = max(1, (count - begin + 1999) // 2000)
        time, channels = self.history.snapshot(slice(begin, count, stride))
        self._visible_time = (float(time[0]), float(time[-1])) if len(time) else None
        if count:
            self.plot.update_curve("input", time, channels["inp"])
            self.plot.update_curve("output", time, channels["out"])
        if published is not None and revision is not None and published.revision != revision:
            status = f"Showing the last valid model from previous settings. {status}"
        self.status.setText(status)
        if published is None:
            self.summary.setText(f"{count} aligned samples · Waiting for a model")
            return
        self.keep.setEnabled(True)
        self._draw_model()

    def _draw_model(self):
        published, count = self.displayed, self.history.count
        record, fit = published.record, published.fit
        t_min, t_max = self._visible_time or (
            float(record.time[record.start]),
            float(record.time[record.end - 1]),
        )
        val_lo, val_hi = (
            max(t_min, float(record.time[record.split])),
            min(t_max, float(record.time[record.end - 1])),
        )
        split_t = float(record.time[record.split])
        self.validation_band.setVisible(val_hi > val_lo)
        if val_hi > val_lo:
            self.validation_band.setRegion((val_lo, val_hi))
        split_visible = t_min <= split_t <= t_max
        self.split_line.setVisible(split_visible)
        self.split_line.setValue(split_t)
        self.input_split_line.setVisible(split_visible)
        self.input_split_line.setValue(split_t)
        pending = max(0, count - record.offset - record.end)
        if hasattr(fit, "result"):
            first, values = fit.result.validation.start, fit.prediction.reshape(-1)
            label = (
                f"{self.pareto_plot._name(fit.selection)} · {fit.model.n_terms} terms · "
                f"Dynamic RRSE {fit.rrse:.4g}{self._rrse_trend} · Static MAE {fit.point.objectives[1]:.4g} {self.output_unit}"
            )
        else:
            warmup = min(fit.model.max_lag, record.end - record.split)
            first, values = record.split + warmup, fit.prediction.reshape(-1)[warmup:]
            label = (
                f"{self.experiment._fit_label(fit)} · {fit.model.n_terms} terms · "
                f"RRSE {fit.rrse:.4g}{self._rrse_trend}"
            )
        equation_html = _live_equation_html(self.experiment, fit.model)
        if equation_html:
            self.equation_label.setText(equation_html)
        pred_time = record.time[first : record.end]
        mask = pred_time >= t_min
        pred_time, pred_values = pred_time[mask], values[mask]
        stride = max(1, (len(pred_time) + 1999) // 2000)
        self.plot.update_curve("prediction", pred_time[::stride], pred_values[::stride])
        self.summary.setText(
            f"{label}\n"
            f"{record.split - record.start} training / {record.end - first} validation "
            f"· {pending} awaiting fit · Updated {published.completed_at:%H:%M:%S}"
        )


def run_live_identification(experiment, board, settings, parent):
    """Keep the controls responsive while collecting and fitting asynchronously."""
    if experiment.pareto_setup is None and settings.get("selection_method", "frols") not in {
        "frols",
        "aols",
    }:
        raise ValueError(
            "Select FROLS or AOLS in Model settings before starting live identification."
        )
    experiment._run_folder = None
    # The static curve, measured or given, is shared by every live Pareto publication.
    if experiment.pareto_setup is not None and not experiment._prepare_pareto_curve(board):
        return
    if experiment.automatic_prbs:
        period = round(experiment.ts * 1e6) / 1e6 if board == "arduino" else experiment.ts
        if not experiment._automatic_prbs_preflight(
            period,
            arduino=board == "arduino",
            **({"industrial": True} if board in ("opcua", "modbus", "industrial") else {}),
        ):
            return
    excitation = experiment._live_excitation(board)
    warmup = identification_reserve(experiment.start_save_time, excitation.period)
    phase = int(board == "arduino")
    with LiveHistory() as history:
        window = LiveIdentificationWindow(
            experiment, history, settings, experiment.perc_value, parent
        )
        try:
            if board == "arduino":
                window.plot.add_pwm_axis("input")
            setup = experiment.pareto_setup
            cancelled = Event()
            fit = (
                experiment._fit_live_record
                if setup is None
                else partial(
                    fit_pareto_preview, experiment, setup=setup, cancelled=cancelled.is_set
                )
            )
            # Fit live windows from 10 samples onward using the exact requested validation share.
            fitter = LiveFitter(
                history, fit, excitation.period, warmup=warmup, block_samples=None, phase=phase
            )
            last_draw = -1.0
            window.show()

            def update(session):
                nonlocal last_draw
                W.QApplication.processEvents()
                if window.stopping:
                    session.request_stop()
                    return
                if fitter.period != excitation.period:
                    # The board confirms its clock before publishing the first sample.
                    fitter.period = excitation.period
                    fitter.warmup = identification_reserve(
                        experiment.start_save_time, excitation.period
                    )
                percent = window.percent.value()
                fitter.configure(
                    window.settings,
                    window=window.samples.value() if window.scope.currentData() == "last" else None,
                    percent=percent,
                    cadence=window.cadence.value(),
                )
                published = fitter.tick()
                now = monotonic()
                if now - last_draw >= 0.15:
                    window.render(published, fitter.status, revision=fitter.revision)
                    last_draw = now

            try:
                experiment._run_live_acquisition(board, excitation, history, update)
            finally:
                cancelled.set()
                chosen = fitter.stop()
                window.stopping = True
                window.close()
            if window.displayed is not None:
                chosen = window.displayed  # the model actually shown when the user stopped
            warmup = identification_reserve(experiment.start_save_time, excitation.period)
            if experiment.identification_error and chosen is not None:
                window.keep_model = True
            if experiment.save and history.count:
                kept = chosen.record if window.keep_model and chosen is not None else None
                experiment._save_live_samples(history, excitation, kept)
            if not window.keep_model:
                if not experiment.identification_error and history.count > warmup + 3:
                    question = (
                        "Build the complete Pareto front?"
                        if setup is not None
                        else "Select a model offline?"
                    )
                    answer = W.QMessageBox.question(
                        parent,
                        "Live acquisition stopped",
                        question,
                        W.QMessageBox.Yes | W.QMessageBox.No,
                        W.QMessageBox.No,
                    )
                    if answer == W.QMessageBox.Yes:
                        record = experiment._record_for_live_search(
                            history, excitation, warmup, phase
                        )
                        if setup is not None:
                            from .multiobjective_identification import configure_pareto

                            full_setup = configure_pareto(setup, parent, allow_sweep=False)
                            if full_setup is None:
                                return
                            experiment._open_pareto(
                                record, window.settings, True, parent, setup=full_setup
                            )
                            if experiment.pareto_result is not None:
                                experiment.identification_record = record
                            return
                        result = experiment._open_offline_search(
                            record, window.settings, True, parent
                        )
                        if result:
                            winner = result.ranked[0].model
                            experiment.identification_record, experiment.acquired_model = (
                                record,
                                winner,
                            )
                            experiment.final_model, experiment.theta, experiment.n_terms = (
                                winner.final_model,
                                winner.theta,
                                winner.n_terms,
                            )
                return
            if chosen is None:
                experiment.identification_error = experiment.identification_error or (
                    "No valid model was ready when live identification stopped."
                )
                return
        finally:
            window.plot.close()
            if window.pareto_plot is not None:
                window.pareto_plot.close()
            window.close()
            window.deleteLater()
            W.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
            W.QApplication.processEvents()
        experiment._show_live_model(chosen, history, excitation, warmup, phase)
