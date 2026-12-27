"""Configure and display one validation-based search on a completed experiment."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from importlib.metadata import version
from itertools import islice, product
from pathlib import Path
from threading import Event

from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

from ..utils.identification import (
    BASES,
    INFORMATION_CRITERIA,
    ORDER_SELECTION_METHODS,
    SELECTION_CHOICES,
    SELECTION_METHODS,
    IdentificationFit,
    estimator_issue,
    method_compatibility_issue,
)
from ..utils.offline_identification import (
    SearchCancelled,
    load_syspy_model,
    offline_partition,
    save_search_report,
    search_offline,
)
from .presentation import style_dialog

DEFAULT_BUDGET = 24
MAX_BUDGET = 64
SEARCH_SECONDS = 90


def _choices(values, selected):
    field = W.QListWidget()
    field.setSelectionMode(W.QAbstractItemView.MultiSelection)
    field.setMinimumHeight(100)
    field.setMaximumHeight(140)
    for key, label in values.items():
        item = W.QListWidgetItem(label)
        item.setData(C.Qt.UserRole, key)
        field.addItem(item)
        item.setSelected(key in selected)
    return field


def _selected(field):
    return tuple(
        field.item(i).data(C.Qt.UserRole)
        for i in range(field.count())
        if field.item(i).isSelected()
    )


def _balanced_grid(options, ranges):
    """Rotate methods and visit opposite ends of each order range first."""
    inputs, outputs, degrees = ranges

    def spread(values):
        for i in range(len(values)):
            yield values[i // 2 if i % 2 == 0 else -(i // 2) - 1]

    def candidates(choices):
        for k, out, inp in product(range(len(degrees)), range(len(outputs)), range(len(inputs))):
            for i, choice in enumerate(choices):
                orders = bilinear if choice[1] == "bilinear" else degree_order
                if k < len(orders):
                    # Cyclic offsets preserve the full Cartesian product for each choice.
                    yield (
                        orders[(k + inp + out + i) % len(orders)],
                        input_order[(inp + i) % len(inputs)],
                        output_order[(out + inp + i) % len(outputs)],
                        choice,
                    )

    input_order, output_order = tuple(spread(inputs)), tuple(spread(outputs))
    degree_order = tuple(spread(degrees))
    bilinear = tuple(d for d in degree_order if d >= 2)
    groups = {}
    for choice in options:
        groups.setdefault(choice[0], []).append(choice)
    active = [candidates(group) for group in groups.values()]
    while active:
        for stream in active.copy():
            item = next(stream, None)
            if item is None:
                active.remove(stream)
            else:
                yield item


def _label(settings):
    method = settings["selection_method"]
    if method == "syspy":
        return f"Saved .syspy · {settings['label']}"
    name = SELECTION_METHODS[method]
    if method in ORDER_SELECTION_METHODS:
        name += " / " + INFORMATION_CRITERIA[settings["information_criterion"]]
    return (
        f"{name} · {BASES[settings['basis']]} · {settings['estimator']} · "
        f"input lag {settings['inp_lag']} · output lag {settings['out_lag']} · degree {settings['degree']}"
    )


class OfflineIdentificationWindow(W.QDialog):
    def __init__(self, experiment, recording, settings, *, previously_seen, parent=None):
        super().__init__(parent)
        from ..system_identification import ESTIMATORS

        self.experiment, self.recording, self.settings = experiment, recording, settings
        self.previously_seen = previously_seen
        self.setWindowTitle("PYDAQ — Automatic offline model selection")
        self.resize(900, 670)
        self.result_data = self.future = self.executor = None
        self.external_models = []
        self.cancel_event = Event()
        self.progress = None
        self.timer = C.QTimer(self, interval=100)
        self.timer.timeout.connect(self._collect)
        layout = W.QVBoxLayout(self)
        self.independence = W.QLabel(wordWrap=True)
        layout.addWidget(self.independence)
        self.setup = W.QWidget()
        fields = W.QGridLayout(self.setup)

        def spin(value, limit=99):
            control = W.QSpinBox(minimum=1, maximum=limit, keyboardTracking=False)
            control.setValue(value)
            control.valueChanged.connect(self.refresh)
            return control

        self.training, self.validation = spin(60), spin(20)
        self.input_min, self.input_max = spin(1, 100), spin(settings.get("inp_lag", 3), 100)
        self.output_min, self.output_max = spin(1, 100), spin(settings.get("out_lag", 3), 100)
        self.degree_min, self.degree_max = spin(1, 8), spin(settings.get("degree", 2), 8)
        self.budget = spin(DEFAULT_BUDGET, MAX_BUDGET)
        self.test_share = W.QLabel()
        for column, (title, editors) in enumerate(
            (
                ("Training / validation share (%)", (self.training, self.validation)),
                ("Input lag range", (self.input_min, self.input_max)),
                ("Output lag range", (self.output_min, self.output_max)),
                ("Degree range (1 for linear ARX)", (self.degree_min, self.degree_max)),
            )
        ):
            fields.addWidget(W.QLabel(title), 0, column)
            row = W.QHBoxLayout()
            for editor in editors:
                row.addWidget(editor)
                editor.setAccessibleName(title)
            fields.addLayout(row, 1, column)
        fields.addWidget(self.test_share, 2, 0)
        fields.addWidget(W.QLabel("Max. candidates"), 2, 1)
        fields.addWidget(self.budget, 2, 2)

        method = settings.get("selection_method", "frols")
        self.methods = _choices(SELECTION_CHOICES, {"frols", "oos" if method == "o2s" else method})
        if not settings.get("merr_static_curve"):
            item = next(
                self.methods.item(i)
                for i in range(self.methods.count())
                if self.methods.item(i).data(C.Qt.UserRole) == "merr"
            )
            item.setSelected(False)
            item.setFlags(item.flags() & ~C.Qt.ItemIsEnabled)
            item.setToolTip("Select a measured static curve in the model settings to search MERR.")
        self.bases = _choices(BASES, {"polynomial", settings.get("basis", "polynomial")})
        self.criteria = _choices(
            INFORMATION_CRITERIA, {"aic", settings.get("information_criterion", "aic")}
        )
        self.estimators = _choices(
            {key: key for key, estimator in ESTIMATORS.items() if not estimator_issue(estimator)},
            {"LeastSquares", settings.get("estimator", "LeastSquares")},
        )
        for column, (title, control) in enumerate(
            (
                ("Methods", self.methods),
                ("Bases", self.bases),
                ("Information criteria", self.criteria),
                ("Estimators", self.estimators),
            )
        ):
            fields.addWidget(W.QLabel(title), 3, column)
            control.setAccessibleName(title)
            control.itemSelectionChanged.connect(self.refresh)
            fields.addWidget(control, 4, column)
        syspy_row = W.QHBoxLayout()
        syspy_row.addWidget(W.QLabel("Saved .syspy models"))
        self.add_syspy = W.QPushButton("Add .syspy…")
        self.add_syspy.clicked.connect(self._add_syspy_models)
        self.clear_syspy = W.QPushButton("Clear", enabled=False)
        self.clear_syspy.clicked.connect(self._clear_syspy_models)
        self.syspy_summary = W.QLabel("None", wordWrap=True)
        syspy_row.addWidget(self.add_syspy)
        syspy_row.addWidget(self.clear_syspy)
        syspy_row.addWidget(self.syspy_summary, 1)
        fields.addLayout(syspy_row, 5, 0, 1, 4)
        layout.addWidget(self.setup)

        self.preview = W.QLabel(wordWrap=True)
        self.progress_note = W.QLabel(wordWrap=True)
        layout.addWidget(self.preview)
        layout.addWidget(self.progress_note)
        self.ranking = W.QTableWidget(0, 3)
        self.ranking.setHorizontalHeaderLabels(("Model configuration", "Terms", "Validation RRSE"))
        self.ranking.horizontalHeader().setSectionResizeMode(0, W.QHeaderView.Stretch)
        self.ranking.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.ranking, 1)
        self.test_label = W.QLabel(wordWrap=True)
        layout.addWidget(self.test_label)
        buttons = W.QHBoxLayout()
        self.start = W.QPushButton("Start search")
        self.start.clicked.connect(self.run)
        self.cancel = W.QPushButton("Close")
        self.cancel.clicked.connect(self.reject)
        self.inspect = W.QPushButton("View best model…", enabled=False)
        self.inspect.clicked.connect(self.show_winner)
        self.save = W.QPushButton("Save model…", enabled=False)
        self.save.clicked.connect(self.save_model)
        self.report = W.QPushButton("Export report…", enabled=False)
        self.report.clicked.connect(self.export_report)
        for button in (self.start, self.cancel, self.inspect, self.save, self.report):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        style_dialog(self)
        self.refresh()

    def _add_syspy_models(self):
        names, _ = W.QFileDialog.getOpenFileNames(
            self, "Select saved SysIdentPy model(s)", "", "SysIdentPy model (*.syspy)"
        )
        if not names:
            return
        existing = {settings["source_path"] for settings, _ in self.external_models}
        issues = []
        for raw_name in names:
            resolved = str(Path(raw_name).resolve())
            if resolved in existing:
                continue
            try:
                loaded = load_syspy_model(resolved)
            except ValueError as exc:
                issues.append(str(exc))
                continue
            self.external_models.append(
                (
                    {
                        "selection_method": "syspy",
                        "source_path": resolved,
                        "label": Path(resolved).name,
                    },
                    loaded,
                )
            )
            existing.add(resolved)
        self._update_syspy_summary()
        if issues:
            self.progress_note.setText(" ".join(issues))
        self.refresh()

    def _clear_syspy_models(self):
        self.external_models.clear()
        self._update_syspy_summary()
        self.refresh()

    def _update_syspy_summary(self):
        if self.external_models:
            text = ", ".join(
                f"{settings['label']} (lag {model.max_lag})"
                for settings, model in self.external_models
            )
        else:
            text = "None"
        self.syspy_summary.setText(text)
        self.clear_syspy.setEnabled(bool(self.external_models))

    def _configuration(self):
        lower = self.input_min.value(), self.output_min.value(), self.degree_min.value()
        upper = self.input_max.value(), self.output_max.value(), self.degree_max.value()
        if any(a > b for a, b in zip(lower, upper)):
            raise ValueError("Each range must end at or above its starting value.")
        methods, bases, criteria, estimators = map(
            _selected, (self.methods, self.bases, self.criteria, self.estimators)
        )
        compatible = [
            (method, basis, criterion, estimator)
            for method, basis in product(methods, bases)
            if not method_compatibility_issue(method, basis, False)
            for criterion in (criteria if method in ORDER_SELECTION_METHODS else ("aic",))
            for estimator in estimators
        ]
        if not compatible and not self.external_models:
            raise ValueError(
                "Choose at least one compatible method, basis, criterion and estimator."
            )

        def make(method, basis, criterion, estimator, inp, out, degree):
            current = self.settings
            method_options = (
                current.get("method_options", {})
                if method == current.get("selection_method")
                else {}
            )
            basis_options = (
                current.get("basis_options", {}) if basis == current.get("basis") else {}
            )
            estimator_options = (
                current.get("estimator_options", {})
                if estimator == current.get("estimator")
                else {}
            )
            return {
                **current,
                "inp_lag": inp,
                "out_lag": out,
                "degree": degree,
                "selection_method": method,
                "basis": basis,
                "information_criterion": criterion,
                "estimator": estimator,
                "ext_lsq": False,
                "method_options": method_options,
                "basis_options": basis_options,
                "estimator_options": estimator_options,
            }

        ranges = [range(a, b + 1) for a, b in zip(lower, upper)]
        if compatible:
            spaces = _balanced_grid(compatible, ranges)
            budget = self.budget.value()
            candidates = [
                make(*choice, inp, out, degree)
                for degree, inp, out, choice in islice(spaces, budget)
            ]
        else:
            candidates = []
        if not candidates and not self.external_models:
            raise ValueError("No compatible model matches these ranges.")
        n_lags = len(ranges[0]) * len(ranges[1])
        total = sum(
            n_lags * (len(ranges[2]) - int(basis == "bilinear" and lower[2] == 1))
            for _, basis, _, _ in compatible
        )
        shares = (
            self.training.value(),
            self.validation.value(),
            100 - self.training.value() - self.validation.value(),
        )
        ext_lag = max((int(model.max_lag) for _, model in self.external_models), default=0)
        cand_lag = max(
            (max(settings["inp_lag"], settings["out_lag"]) for settings in candidates), default=0
        )
        lag = max(1, ext_lag, cand_lag)
        return (
            candidates,
            total,
            offline_partition(self.recording, shares, lag=lag, check_data=False),
        )

    def refresh(self):
        self.exploratory = self.previously_seen or getattr(self.experiment, "_offline_seen", False)
        self.independence.setText(
            "Exploratory search · Some samples have already been used or viewed."
            if self.exploratory
            else "Reserved test · Evaluated once after choosing the winner."
        )
        self.test_share.setText(
            f"Reserved test {100 - self.training.value() - self.validation.value()}%"
        )
        try:
            candidates, total, partition = self._configuration()
        except ValueError as exc:
            self.preview.setText(str(exc))
            self.start.setEnabled(False)
        else:
            train, valid, test = partition.counts
            extra = f" + {len(self.external_models)} saved .syspy" if self.external_models else ""
            self.preview.setText(
                f"{train} training / {valid} validation / {test} test samples · "
                f"{len(candidates)} of {total} eligible candidates scheduled{extra} · {total - len(candidates)} over budget · "
                f"{SEARCH_SECONDS} s between-fit budget"
            )
            self.start.setEnabled(True)

    def run(self):
        candidates, _, part = self._configuration()
        shares = self.training.value(), self.validation.value()
        record = self.recording
        self.cancel_event.clear()
        self.start.setEnabled(False)
        self.setup.setEnabled(False)
        self.cancel.setText("Cancel search")
        self.progress_note.setText("Checking the recording…")

        def update(done, total, settings):
            self.progress = (done, total, settings)

        def work():
            verified = offline_partition(record, (*shares, 100 - sum(shares)), lag=part.lag)
            model = self.experiment._configured_model(self.settings)
            curve_error = None
            if any(candidate["selection_method"] == "merr" for candidate in candidates):
                try:
                    model._merr_frozen_curve = model._merr_curve()
                except ValueError as exc:
                    curve_error = str(exc)

            def fit(settings, command, response):
                if curve_error and settings["selection_method"] == "merr":
                    raise ValueError(curve_error)
                return model._fit_offline_candidate(settings, command, response)

            return search_offline(
                record,
                verified,
                candidates,
                fit,
                external_models=list(self.external_models),
                cancelled=self.cancel_event.is_set,
                progress=update,
                seconds=SEARCH_SECONDS,
            )

        self.executor = ThreadPoolExecutor(max_workers=1)
        self.future = self.executor.submit(work)
        self.executor.shutdown(wait=False)
        self.timer.start()

    def _collect(self):
        if self.progress is not None and not self.cancel_event.is_set():
            done, total, settings = self.progress
            note = (
                _label(settings) if settings else "Scoring the selected model on the reserved test"
            )
            self.progress_note.setText(f"{done} / {total} candidates · {note}")
        if not self.future.done():
            return
        self.timer.stop()
        self.cancel.setText("Close")
        try:
            result = self.future.result()
            if self.cancel_event.is_set():
                raise SearchCancelled()
        except SearchCancelled:
            self.progress_note.setText("Search cancelled.")
        except Exception as exc:
            self.progress_note.setText(str(exc))
        else:
            self._render_result(result)
            return
        self.future = None
        self.cancel.setEnabled(True)
        self.setup.setEnabled(True)
        self.refresh()

    def _render_result(self, result):
        self.result_data = result
        self.experiment._offline_seen = True
        self.ranking.setRowCount(len(result.ranked) + len(result.rejected))
        rows = [
            (_label(item.settings), str(item.model.n_terms), f"{item.rrse:.6g}")
            for item in result.ranked
        ]
        rows += [(_label(settings), "—", reason) for settings, reason in result.rejected]
        for row, values in enumerate(rows):
            for column, text in enumerate(values):
                item = W.QTableWidgetItem(text)
                item.setToolTip(text)
                self.ranking.setItem(row, column, item)
        part = result.partition
        measured = part.test_score
        details = (
            f"{measured.stop - measured.start} scored samples · "
            f"{self.recording.time[measured.start]:.4g}–{self.recording.time[measured.stop - 1]:.4g} s"
        )
        score = (
            f"Reserved test RRSE {result.test_rrse:.6g}"
            if result.test_rrse is not None
            else (f"Reserved test unavailable · {result.test_issue}")
        )
        prefix = "Exploratory · " if self.exploratory else ""
        self.test_label.setText(f"{prefix}{score} · {details}")
        self.progress_note.setText(
            f"{len(result.ranked)} ranked / {len(result.rejected)} rejected / "
            f"{result.skipped} skipped · {result.elapsed:.3g} s"
        )
        for button in (self.inspect, self.save, self.report, self.cancel):
            button.setEnabled(True)

    def winner(self):
        return self.result_data.ranked[0]

    def show_winner(self):
        result, winner = self.result_data, self.winner()
        partition = result.partition
        record = replace(
            self.recording,
            start=partition.training.start,
            split=partition.validation.start,
            end=partition.validation.stop,
            validation_warmup=partition.lag,
        )
        fit = IdentificationFit(
            winner.model,
            winner.prediction.reshape(-1, 1),
            winner.rrse,
            winner.settings["selection_method"],
        )
        config = (
            self.settings if winner.settings.get("selection_method") == "syspy" else winner.settings
        )
        model = self.experiment._configured_model(config)
        model._show_identification(record, fit)

    def save_model(self):
        from ..system_identification import _save_fitted_model

        name, _ = W.QFileDialog.getSaveFileName(
            self, "Save selected model", "", "SysIdentPy model (*.syspy)"
        )
        if name:
            try:
                _save_fitted_model(self.winner().model, Path(name).with_suffix(".syspy"))
            except OSError as exc:
                self.progress_note.setText(str(exc))

    def export_report(self):
        result = self.result_data
        name, _ = W.QFileDialog.getSaveFileName(self, "Export search report", "", "JSON (*.json)")
        if not name:
            return
        part = result.partition
        intervals = {}
        for label in ("training", "validation", "test", "validation_score", "test_score"):
            region = getattr(part, label)
            intervals[label] = {
                "indices": [
                    self.recording.offset + region.start,
                    self.recording.offset + region.stop,
                ],
                "count": region.stop - region.start,
                "time_s": [
                    float(self.recording.time[region.start]),
                    float(self.recording.time[region.stop - 1]),
                ],
            }
        report = dict(
            schema="pydaq-offline-identification-v1",
            exploratory=self.exploratory,
            versions={package: version(package) for package in ("sysidentpy", "numpy", "scipy")},
            intervals=intervals,
            lag_warmup=part.lag,
            skipped=result.skipped,
            seconds=result.elapsed,
            test_rrse=result.test_rrse,
            test_issue=result.test_issue,
            ranking=[
                dict(
                    model=item.settings, n_terms=int(item.model.n_terms), validation_rrse=item.rrse
                )
                for item in result.ranked
            ],
            rejected=[dict(model=settings, reason=reason) for settings, reason in result.rejected],
        )
        try:
            save_search_report(name, report)
        except (OSError, TypeError, ValueError) as exc:
            self.progress_note.setText(str(exc))

    def reject(self):
        if self.future is not None and not self.future.done():
            self.cancel_event.set()
            self.cancel.setEnabled(False)
            self.progress_note.setText("Cancelling after the current fit…")
            return
        super().reject()


def open_offline_identification(experiment, record, settings, previously_seen, parent=None):
    editor = OfflineIdentificationWindow(
        experiment, record, settings, previously_seen=previously_seen, parent=parent
    )
    editor.exec()
    return editor.result_data
