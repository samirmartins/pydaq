from PySide6 import QtWidgets as W
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QIcon

from ..uis.ui_PyDAQ_system_identification_settings_widget import Ui_SystemIdentificationSettings_W
from ..utils.identification import (
    BASES,
    INFORMATION_CRITERIA,
    METHOD_PARAMETER_LABELS,
    METHOD_PARAMETERS,
    NO_EXTENDED_LEAST_SQUARES,
    ORDER_SELECTION_METHODS,
    SELECTION_CHOICES,
    SELECTION_METHODS,
    UNIVARIATE_BASES,
    aols_keywords,
    basis_keywords,
    criterion_keywords,
    estimator_defaults,
    estimator_issue,
    estimator_keywords,
    fourier_keywords,
    method_compatibility_issue,
    method_keywords,
    method_parameter_visible,
    supports_extended_least_squares,
)
from .presentation import editor_layout, style_dialog

_ESTIMATOR_LABELS = {
    "alpha": "Regularization",
    "delta": "Initial covariance scale",
    "lam": "Forgetting factor",
    "mu": "Adaptation step",
    "uiter": "Extended least squares iterations",
    "offset_covariance": "Covariance offset",
    "gama": "Leakage",
    "eps": "Numerical offset",
    "weight": "Mixing weight",
    "damp": "Damping",
    "atol": "Absolute tolerance",
    "btol": "Relative tolerance",
    "tol": "Tolerance",
}


class SysIdentConfig_W(W.QDialog):
    def __init__(self, parent=None, *, pareto=False, allow_syspy=False, allow_offline=False):
        super().__init__(parent)
        self.pareto = pareto
        self.allow_offline = allow_offline and not pareto
        self.syspy_path = None
        self.ui = Ui_SystemIdentificationSettings_W()
        self.ui.setupUi(self)
        self.ui.perc_data_val_in.setRange(1, 99)
        # SysIdentPy encodes the signal number in the thousands digit.
        for lag in (self.ui.inp_lag_sysid_in, self.ui.out_lag_sysid_in):
            lag.setRange(1, 999)
        self.ui.degree_sysid_in.setMinimum(1)
        self.ui.num_inf_value_sysid_in.setMinimum(1)
        old_body = self.layout().takeAt(0).widget()
        self._estimators = {}
        self._drafts = {}
        self._active_estimator = ""
        self.estimator_fields = {}

        self.family = self._combo({"linear": "Linear (ARX)", "nonlinear": "Nonlinear (NARX)"})
        self.offline_selection = W.QCheckBox("Automatic model selection")
        self.offline_selection.setToolTip(
            "Compare models after acquisition and reserve separate data for testing."
        )
        self.offline_selection.setVisible(self.allow_offline)
        self.offline_selection.toggled.connect(self._refresh)
        self.advanced = W.QCheckBox("Advanced settings")
        self.method = self._combo(SELECTION_CHOICES)
        self.criterion = self._combo(INFORMATION_CRITERIA)
        self.apress_lambda = W.QLineEdit("1.0")
        self.basis = self._combo(BASES)
        self.aols_terms = self._positive_int()
        self.aols_group_size = self._positive_int()
        self.aols_threshold = W.QLineEdit()
        self.fourier_harmonics = self._positive_int()
        self.fourier_period = W.QLineEdit()
        self.fourier_ensemble = W.QCheckBox("Include polynomial terms")
        self.basis_ensemble = W.QCheckBox("Include lagged variables")
        self.basis_bias = W.QCheckBox("Include intercept", checked=True)
        self.ui.true_ext_lsq = W.QCheckBox("Extended least squares")
        self.ui.true_ext_lsq.setToolTip("Fit a residual model to reduce estimation bias.")
        self.els_reason = W.QLabel(wordWrap=True)
        self.estimator_form = W.QFormLayout()

        basic = W.QFormLayout()
        basic.addRow("Model", self.family)
        basic.addRow("Input lag limit", self.ui.inp_lag_sysid_in)
        basic.addRow("Output lag limit", self.ui.out_lag_sysid_in)
        basic.addRow("Validation (%)", self.ui.perc_data_val_in)
        basic.addRow("", self.offline_selection)
        self.layout().addLayout(basic)
        self.layout().addWidget(self.advanced)

        self.details = W.QWidget()
        details = W.QVBoxLayout(self.details)
        details.setContentsMargins(0, 0, 0, 0)
        selection = W.QGroupBox("Term selection")
        form = W.QFormLayout(selection)
        form.addRow("Method", self.method)
        form.addRow("Basis", self.basis)
        form.addRow("Polynomial degree", self.ui.degree_sysid_in)
        self.frols_controls = self._fields(
            (
                ("Information criterion", self.criterion),
                ("Maximum terms to evaluate", self.ui.num_inf_value_sysid_in),
            )
        )
        self.apress_controls = self._fields((("APRESS lambda", self.apress_lambda),))
        self.aols_controls = self._fields(
            (
                ("Term limit", self.aols_terms),
                ("Terms per iteration", self.aols_group_size),
                ("Residual threshold", self.aols_threshold),
            )
        )
        self.fourier_controls = self._fields(
            (
                ("Harmonics", self.fourier_harmonics),
                ("Fourier basis period", self.fourier_period),
                ("", self.fourier_ensemble),
            )
        )
        self.basis_controls = self._fields((("", self.basis_ensemble), ("", self.basis_bias)))
        for controls in (
            self.frols_controls,
            self.apress_controls,
            self.aols_controls,
            self.fourier_controls,
            self.basis_controls,
        ):
            form.addRow(controls)
        self.method_fields = {}
        for name, spec in {
            key: value for fields in METHOD_PARAMETERS.values() for key, value in fields.items()
        }.items():
            if isinstance(spec[0], str):
                field = self._combo({choice: choice for choice in spec})
                field.currentIndexChanged.connect(self._refresh)
            else:
                field = W.QLineEdit(str(spec[0]))
                field.textChanged.connect(self._refresh)
            controls = self._fields(((METHOD_PARAMETER_LABELS[name], field),))
            form.addRow(controls)
            self.method_fields[name] = (controls, field)
        self.merr_static_curve = W.QLineEdit()
        self.merr_static_curve.setAccessibleName("MERR static curve")
        self.merr_static_curve.textChanged.connect(self._refresh)
        browse = W.QPushButton("Browse…")
        browse.clicked.connect(self._choose_static_curve)
        curve_path = W.QHBoxLayout()
        curve_path.addWidget(self.merr_static_curve, 1)
        curve_path.addWidget(browse)
        self.merr_controls = W.QWidget()
        curve_form = W.QFormLayout(self.merr_controls)
        curve_form.setContentsMargins(0, 0, 0, 0)
        curve_form.addRow("Measured static curve", curve_path)
        form.addRow(self.merr_controls)
        details.addWidget(selection)

        self.estimation = W.QGroupBox("Estimation")
        form = W.QFormLayout(self.estimation)
        form.addRow("Estimator", self.ui.esti_sysid_in)
        form.addRow(self.ui.true_ext_lsq)
        form.addRow(self.els_reason)
        form.addRow(self.estimator_form)
        details.addWidget(self.estimation)
        self.layout().addWidget(self.details)
        old_body.deleteLater()

        self.apply = W.QPushButton("Apply", objectName="applySettings")
        self.apply.clicked.connect(self.accept)
        actions = [self.apply]
        if allow_syspy:
            self.load_syspy = W.QPushButton("Load .syspy…")
            self.load_syspy.clicked.connect(self._choose_syspy)
            actions.insert(0, self.load_syspy)
        style_dialog(self)
        editor_layout(self, "System Identification / Model", actions, "", 870, 565)
        self.setWindowTitle("System Identification — Model Settings")
        self.setWindowIcon(QIcon(":/imgs/imgs/favicon.ico"))
        self.advanced.toggled.connect(self.details.setVisible)
        self.details.hide()
        self.family.currentIndexChanged.connect(self._select_family)
        self.ui.esti_sysid_in.currentTextChanged.connect(self._select_estimator)
        for field in (self.method, self.criterion, self.basis):
            field.currentIndexChanged.connect(self._refresh)
        for field in (
            self.ui.degree_sysid_in,
            self.aols_terms,
            self.aols_group_size,
            self.fourier_harmonics,
        ):
            field.valueChanged.connect(self._refresh)
        self.aols_threshold.textChanged.connect(self._refresh)
        self.apress_lambda.textChanged.connect(self._refresh)
        self.fourier_period.textChanged.connect(self._refresh)
        self.ui.true_ext_lsq.toggled.connect(self._refresh)
        self.basis_bias.toggled.connect(self._refresh)
        self.basis_ensemble.toggled.connect(self._refresh)
        self.apply.setEnabled(False)

    @staticmethod
    def _combo(choices):
        combo = W.QComboBox()
        for key, label in choices.items():
            combo.addItem(label, key)
        return combo

    @staticmethod
    def _positive_int():
        field = W.QSpinBox(keyboardTracking=False)
        field.setRange(1, 999999999)
        return field

    @staticmethod
    def _fields(entries):
        group = W.QWidget()
        form = W.QFormLayout(group)
        form.setContentsMargins(0, 0, 0, 0)
        for label, field in entries:
            form.addRow(label, field)
        return group

    def _choose_syspy(self):
        path, _ = W.QFileDialog.getOpenFileName(
            self, "Select saved SysIdentPy model", "", "SysIdentPy model (*.syspy)"
        )
        if path:
            self.syspy_path = path
            self.accept()

    def load(self, settings, estimators):
        self._estimators = estimators
        name = settings["estimator"]
        self._drafts = {
            name: {key: str(value) for key, value in settings.get("estimator_options", {}).items()}
        }
        self.ui.degree_sysid_in.setValue(settings["degree"])
        self.ui.out_lag_sysid_in.setValue(settings["out_lag"])
        self.ui.inp_lag_sysid_in.setValue(settings["inp_lag"])
        self.ui.num_inf_value_sysid_in.setValue(settings["num_info_values"])
        self.ui.perc_data_val_in.setValue(settings["perc_value"])
        method = settings.get("selection_method", "frols")
        self.method.setCurrentIndex(self.method.findData("oos" if method == "o2s" else method))
        for field, key, default in (
            (self.criterion, "information_criterion", "aic"),
            (self.basis, "basis", "polynomial"),
        ):
            field.setCurrentIndex(field.findData(settings.get(key, default)))
        self.aols_terms.setValue(settings.get("aols_terms", 3))
        self.aols_group_size.setValue(settings.get("aols_group_size", 1))
        self.aols_threshold.setText(str(settings.get("aols_threshold", 1e-9)))
        self.apress_lambda.setText(str(settings.get("apress_lambda", 1.0)))
        for key, value in settings.get("method_options", {}).items():
            if key in self.method_fields:
                field = self.method_fields[key][1]
                if isinstance(field, W.QComboBox):
                    field.setCurrentIndex(field.findData(value))
                else:
                    field.setText(str(value))
        self.merr_static_curve.setText(settings.get("merr_static_curve", ""))
        self.fourier_harmonics.setValue(settings.get("fourier_harmonics", 1))
        self.fourier_period.setText(str(settings.get("fourier_period", 6.283185307179586)))
        self.fourier_ensemble.setChecked(settings.get("fourier_ensemble", True))
        basis_options = settings.get("basis_options", {})
        self.basis_bias.setChecked(basis_options.get("include_bias", True))
        self.basis_ensemble.setChecked(basis_options.get("ensemble", False))
        with QSignalBlocker(self.ui.esti_sysid_in):
            for item, estimator in estimators.items():
                self.ui.esti_sysid_in.addItem(item)
                reason = estimator_issue(estimator)
                if reason:
                    index = self.ui.esti_sysid_in.count() - 1
                    self.ui.esti_sysid_in.setItemData(index, reason, Qt.ToolTipRole)
                    self.ui.esti_sysid_in.model().item(index).setEnabled(False)
            self.ui.esti_sysid_in.setCurrentText(name)
        with QSignalBlocker(self.ui.true_ext_lsq):
            self.ui.true_ext_lsq.setChecked(settings["ext_lsq"])
        self._select_estimator(self.ui.esti_sysid_in.currentText())

    def _select_family(self):
        if self.family.currentData() == "linear":
            self.basis.setCurrentIndex(self.basis.findData("polynomial"))
            self.ui.degree_sysid_in.setValue(1)
        elif self.basis.currentData() == "polynomial":
            self.ui.degree_sysid_in.setValue(max(2, self.ui.degree_sysid_in.value()))

    def _select_estimator(self, name):
        if self._active_estimator:
            self._drafts[self._active_estimator] = {
                key: field.text() for key, field in self.estimator_fields.items()
            }
        self._active_estimator = name
        while self.estimator_form.rowCount():
            self.estimator_form.removeRow(0)
        self.estimator_fields = {}
        estimator = self._estimators.get(name)
        if estimator:
            for key, value in estimator_defaults(estimator).items():
                field = W.QLineEdit(self._drafts.get(name, {}).get(key, str(value)))
                field.textChanged.connect(self._refresh)
                self.estimator_fields[key] = field
                self.estimator_form.addRow(_ESTIMATOR_LABELS[key], field)
        self._refresh()

    def _refresh(self):
        method = self.method.currentData()
        is_aols = method == "aols"
        is_fourier = self.basis.currentData() == "fourier"
        with QSignalBlocker(self.family):
            linear = (
                self.basis.currentData() == "polynomial" and self.ui.degree_sysid_in.value() == 1
            )
            self.family.setCurrentIndex(self.family.findData("linear" if linear else "nonlinear"))
        self.frols_controls.setVisible(method in ORDER_SELECTION_METHODS)
        self.apress_controls.setVisible(
            method in ORDER_SELECTION_METHODS and self.criterion.currentData() == "apress"
        )
        choices = self._method_choices()
        for name, (controls, _) in self.method_fields.items():
            controls.setVisible(not self.pareto and method_parameter_visible(method, name, choices))
        self.aols_controls.setVisible(is_aols)
        self.fourier_controls.setVisible(is_fourier)
        basis = self.basis.currentData()
        self.merr_controls.setVisible(method == "merr" and not self.pareto)
        self.basis_controls.setVisible(basis in UNIVARIATE_BASES or basis == "bilinear")
        self.basis_ensemble.setVisible(basis in UNIVARIATE_BASES)
        estimator = self._estimators.get(self.ui.esti_sysid_in.currentText())
        els_reason = ""
        if method in NO_EXTENDED_LEAST_SQUARES:
            els_reason = f"{SELECTION_METHODS[method]} does not apply extended least squares."
        elif estimator and not supports_extended_least_squares(estimator):
            els_reason = "Extended least squares is unavailable for this estimator."
        if els_reason:
            with QSignalBlocker(self.ui.true_ext_lsq):
                self.ui.true_ext_lsq.setChecked(False)
        self.ui.true_ext_lsq.setEnabled(not els_reason)
        self.els_reason.setText(els_reason)
        self.els_reason.setVisible(bool(els_reason))
        if iterations := self.estimator_fields.get("uiter"):
            visible = self.ui.true_ext_lsq.isChecked()
            iterations.setVisible(visible)
            self.estimator_form.labelForField(iterations).setVisible(visible)
        if estimator is None:
            return
        try:
            self.settings()
        except ValueError as error:
            self.context.setText(str(error))
            self.apply.setEnabled(False)
        else:
            selection = SELECTION_METHODS[method]
            if method in ORDER_SELECTION_METHODS:
                selection += f" · {INFORMATION_CRITERIA[self.criterion.currentData()]}"
            note = (
                "Automatic model selection reserves a separate test set."
                if self.allow_offline and self.offline_selection.isChecked()
                else "The validation portion is held out of fitting."
            )
            self.context.setText(
                f"{selection}\n{BASES[self.basis.currentData()]} basis\n"
                f"{self.ui.esti_sysid_in.currentText()}\n\n{note}"
            )
            self.apply.setEnabled(True)

    def _method_choices(self):
        return {
            name: field.currentData()
            for name, (_, field) in self.method_fields.items()
            if isinstance(field, W.QComboBox)
            and name in METHOD_PARAMETERS.get(self.method.currentData(), {})
        }

    def _choose_static_curve(self):
        name, _ = W.QFileDialog.getOpenFileName(
            self, "Measured static curve", "", "Data files (*.dat *.csv *.txt)"
        )
        if name:
            self.merr_static_curve.setText(name)

    def settings(self):
        name = self.ui.esti_sysid_in.currentText()
        estimator = self._estimators[name]
        unbiased = self.ui.true_ext_lsq.isChecked()
        defaults = estimator_defaults(estimator)
        options = {}
        for key, field in self.estimator_fields.items():
            if key == "uiter" and not unbiased:
                continue
            try:
                value = float(field.text())
            except ValueError as error:
                raise ValueError(f"Enter a number for {_ESTIMATOR_LABELS[key].lower()}.") from error
            if value != defaults[key]:
                options[key] = value
        estimator_keywords(estimator, options, unbiased)
        method, basis = self.method.currentData(), self.basis.currentData()
        if issue := method_compatibility_issue(method, basis, unbiased):
            raise ValueError(issue)
        curve = self.merr_static_curve.text().strip()
        if method == "merr" and not self.pareto and not curve:
            raise ValueError(
                "Select a measured static curve with input and output columns for MERR."
            )
        basis_options = {}
        if basis in UNIVARIATE_BASES:
            basis_options["ensemble"] = self.basis_ensemble.isChecked()
        if basis in UNIVARIATE_BASES or basis == "bilinear":
            basis_options["include_bias"] = self.basis_bias.isChecked()
        if basis == "bilinear" and self.ui.degree_sysid_in.value() < 2:
            raise ValueError("Use degree 2 or greater with Bilinear.")
        basis_options = basis_keywords(basis, basis_options)
        try:
            apress_lambda = float(self.apress_lambda.text())
        except ValueError:
            apress_lambda = float("nan")
        if method in ORDER_SELECTION_METHODS:
            criterion_keywords(self.criterion.currentData(), apress_lambda)
        method_options = self._method_choices()
        for key in METHOD_PARAMETERS.get(method, {}):
            if key in method_options or not method_parameter_visible(method, key, method_options):
                continue
            try:
                method_options[key] = float(self.method_fields[key][1].text())
            except ValueError as error:
                raise ValueError(
                    f"Enter a number for {METHOD_PARAMETER_LABELS[key].lower()}."
                ) from error
        method_options = {} if self.pareto else method_keywords(method, method_options)
        try:
            threshold = float(self.aols_threshold.text())
        except ValueError as error:
            if method == "aols":
                raise ValueError("Enter a number for the AOLS residual threshold.") from error
            threshold = 1e-9
        if method == "aols":
            aols_keywords(
                self.aols_terms.value(), self.aols_group_size.value(), threshold, unbiased
            )
        try:
            period = float(self.fourier_period.text())
        except ValueError as error:
            if basis == "fourier":
                raise ValueError("Enter a number for the Fourier basis period.") from error
            period = 6.283185307179586
        if basis == "fourier":
            from sysidentpy.basis_function import Fourier

            if not hasattr(Fourier, "_get_feature_codes"):
                raise ValueError(
                    "This SysIdentPy version does not supply Fourier feature codes for model results."
                )
            fourier_keywords(
                self.fourier_harmonics.value(), period, self.fourier_ensemble.isChecked()
            )
        return dict(
            degree=self.ui.degree_sysid_in.value(),
            out_lag=self.ui.out_lag_sysid_in.value(),
            inp_lag=self.ui.inp_lag_sysid_in.value(),
            num_info_values=self.ui.num_inf_value_sysid_in.value(),
            perc_value=self.ui.perc_data_val_in.value(),
            estimator=name,
            ext_lsq=unbiased,
            estimator_options=options,
            selection_method=method,
            information_criterion=self.criterion.currentData(),
            apress_lambda=apress_lambda,
            method_options=method_options,
            merr_static_curve=curve,
            aols_terms=self.aols_terms.value(),
            aols_group_size=self.aols_group_size.value(),
            aols_threshold=threshold,
            basis=basis,
            basis_options=basis_options,
            fourier_harmonics=self.fourier_harmonics.value(),
            fourier_period=period,
            fourier_ensemble=self.fourier_ensemble.isChecked(),
        )

    def accept(self):
        self._refresh()
        if self.apply.isEnabled():
            super().accept()

    def close_dialog(self):
        self.close()
