"""Interactive controls and published model view for a continuous experiment."""

from time import monotonic

import pyqtgraph as pg
from PySide6 import QtWidgets as W

from ..utils.live_identification import LiveFitter, LiveHistory
from ..utils.prbs_design import identification_reserve
from .getmodel_sysconfig_arduino_widget import SysIdentConfig_W
from .presentation import style_dialog
from .realtime_plot import RealtimePlotWidget


class LiveIdentificationWindow(W.QDialog):
    def __init__(self, experiment, history, settings, percent, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PYDAQ — Live system identification")
        self.experiment, self.history, self.settings = experiment, history, settings
        self.resize(900, 650)
        self.stopping = False
        self.keep_model = False

        layout = W.QVBoxLayout(self)
        controls = W.QHBoxLayout()
        self.scope = W.QComboBox()
        self.scope.addItem("From the start", "all")
        self.scope.addItem("Last X samples", "last")
        self.samples = W.QSpinBox(minimum=4, maximum=2_000_000_000, value=1000, keyboardTracking=False)
        self.percent = W.QSpinBox(minimum=1, maximum=99, value=int(percent), keyboardTracking=False, suffix="%")
        self.cadence = W.QDoubleSpinBox(minimum=.5, maximum=120, value=2, suffix=" s", keyboardTracking=False)
        for label, field in (("Fit data", self.scope), ("X", self.samples),
                             ("Validation", self.percent), ("Fit interval", self.cadence)):
            caption = W.QLabel(label)
            caption.setBuddy(field)
            field.setAccessibleName(label)
            controls.addWidget(caption)
            controls.addWidget(field)
        self.scope.currentIndexChanged.connect(lambda: self.samples.setEnabled(self.scope.currentData() == "last"))
        self.samples.setEnabled(False)
        settings_button = W.QPushButton("Model settings…")
        settings_button.clicked.connect(self.edit)
        controls.addWidget(settings_button)
        layout.addLayout(controls)

        self.summary = W.QLabel("Waiting for samples")
        self.status = W.QLabel("Waiting for usable samples.", wordWrap=True)
        if plan := experiment.prbs_design:
            selection = experiment.prbs_selection
            layout.addWidget(W.QLabel(f"Automatic PRBS · τ {selection.tau:.4g} s · "
                                      f"Settling {selection.settling_time:.4g} s · {plan.bits} bits · "
                                      f"{plan.samples_per_bit} samples per bit · "
                                      f"{plan.period_samples * plan.sample_period:g} s per period"))
        layout.addWidget(self.summary)
        layout.addWidget(self.status)
        self.plot = RealtimePlotWidget(parent=self)
        panel = self.plot.add_panel("live", ylabel="Voltage (V)", xlabel="Experiment time (s)")
        self.plot.add_curve("live", "output", label="Measured output")
        self.plot.add_curve("live", "input", label="Applied input", step_mode=True)
        self.plot.add_curve("live", "prediction", label="Free-run prediction", dashed=True)
        self.training_band = pg.LinearRegionItem(movable=False, brush=(56, 142, 128, 32), pen=None)
        self.validation_band = pg.LinearRegionItem(movable=False, brush=(37, 117, 193, 55), pen=None)
        self.pending_band = pg.LinearRegionItem(movable=False, brush=(99, 116, 135, 30), pen=None)
        self.split_line = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#24598D", width=2))
        for item in (self.training_band, self.validation_band, self.pending_band, self.split_line):
            item.hide()
            panel.addItem(item, ignoreBounds=True)
        self.validation_label = pg.InfLineLabel(self.split_line, "Validation", position=.9, color="#173653")
        key = W.QLabel("Shaded intervals   Training · Validation · Awaiting fit")
        layout.addWidget(key)
        layout.addWidget(self.plot, 1)

        actions = W.QHBoxLayout()
        actions.addStretch()
        stop = W.QPushButton("Stop")
        stop.clicked.connect(lambda: self.stop(False))
        self.keep = W.QPushButton("Stop and keep this model", enabled=False)
        self.keep.clicked.connect(lambda: self.stop(True))
        actions.addWidget(stop)
        actions.addWidget(self.keep)
        layout.addLayout(actions)
        style_dialog(self)

    def edit(self):
        from ..get_model import ESTIMATORS

        dialog = SysIdentConfig_W(self)
        draft = {**self.settings, "perc_value": self.percent.value()}
        dialog.load(draft, ESTIMATORS)
        for index in range(dialog.method.count()):
            if dialog.method.itemData(index) not in {"frols", "aols"}:
                item = dialog.method.model().item(index)
                item.setEnabled(False)
                item.setToolTip("Available in fixed-duration identification and offline search.")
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

    def render(self, published, status):
        count = self.history.count
        begin = published.record.offset if published else max(0, count - 2000)
        stride = max(1, (count - begin + 1999) // 2000)
        time, channels = self.history.snapshot(slice(begin, count, stride))
        if count:
            self.plot.update_curve("input", time, channels["inp"])
            self.plot.update_curve("output", time, channels["out"])
        self.status.setText(status)
        if published is None:
            self.summary.setText(f"{count} aligned samples · Waiting for a model")
            return
        self.keep.setEnabled(True)
        record, fit = published.record, published.fit
        self.training_band.setRegion((record.time[record.start], record.time[record.split]))
        self.validation_band.setRegion((record.time[record.split], record.time[record.end - 1]))
        self.split_line.setValue(record.time[record.split])
        for item in (self.training_band, self.validation_band, self.split_line):
            item.show()
        pending = max(0, count - record.offset - record.end)
        self.pending_band.setVisible(bool(pending))
        if pending:
            end_time, _ = self.history.snapshot(slice(count - 1, count))
            self.pending_band.setRegion((record.time[record.end - 1], end_time[-1]))
        warmup = min(fit.model.max_lag, record.end - record.split)
        stride = max(1, (record.end - record.split + 1999) // 2000)
        self.plot.update_curve("prediction", record.time[record.split + warmup:record.end:stride],
                               fit.prediction.reshape(-1)[warmup::stride])
        self.summary.setText(f"{self.experiment._fit_label(fit)} · {fit.model.n_terms} terms · RRSE {fit.rrse:.4g}\n"
                             f"{record.split - record.start} training / {record.end - record.split} validation "
                             f"· {pending} awaiting fit · Updated {published.completed_at:%H:%M:%S}")


def run_live_identification(experiment, board, settings, parent):
    """Keep the controls responsive while collecting and fitting asynchronously."""
    if settings.get("selection_method", "frols") not in {"frols", "aols"}:
        raise ValueError("Select FROLS or AOLS in Advanced settings before starting live identification.")
    if experiment.automatic_prbs:
        period = round(experiment.ts * 1e6) / 1e6 if board == "arduino" else experiment.ts
        if not experiment._automatic_prbs_preflight(period, arduino=board == "arduino"):
            return
    excitation = experiment._live_excitation(board)
    warmup = identification_reserve(experiment.start_save_time, excitation.period)
    phase = int(board == "arduino")
    with LiveHistory() as history:
        window = LiveIdentificationWindow(experiment, history, settings, experiment.perc_value, parent)
        fitter = LiveFitter(history, experiment._fit_live_record, excitation.period,
                            warmup=warmup, block_samples=excitation.block_samples, phase=phase)
        last_draw = -1.
        window.show()

        def update(session):
            nonlocal last_draw
            W.QApplication.processEvents()
            if window.stopping:
                session.request_stop()
                return
            percent = window.percent.value()
            fitter.configure(window.settings,
                             window=window.samples.value() if window.scope.currentData() == "last" else None,
                             percent=percent, cadence=window.cadence.value())
            published = fitter.tick()
            now = monotonic()
            if now - last_draw >= .15:
                window.render(published, fitter.status)
                last_draw = now

        try:
            experiment._run_live_acquisition(board, excitation, history, update)
        finally:
            chosen = fitter.stop()
            window.stopping = True
            window.close()
        if experiment.save and history.count:
            experiment._save_live_samples(history, excitation)
        if experiment.identification_error and chosen is not None:
            window.keep_model = True
        if not window.keep_model:
            if not experiment.identification_error and history.count > warmup + 3:
                answer = W.QMessageBox.question(parent, "Live acquisition stopped", "Select a model offline?",
                                               W.QMessageBox.Yes | W.QMessageBox.No, W.QMessageBox.No)
                if answer == W.QMessageBox.Yes:
                    record = experiment._record_for_live_search(history, excitation, warmup, phase)
                    result = experiment._open_offline_search(record, window.settings, True, parent)
                    if result:
                        winner = result.ranked[0].model
                        experiment.identification_record, experiment.acquired_model = record, winner
                        experiment.final_model, experiment.theta, experiment.n_terms = (
                            winner.final_model, winner.theta, winner.n_terms
                        )
            return
        if chosen is None:
            experiment.identification_error = experiment.identification_error or (
                "No valid model was ready when live identification stopped."
            )
            return
        experiment._show_live_model(chosen, history, excitation, warmup, phase)
