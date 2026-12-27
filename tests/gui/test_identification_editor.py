import pytest

from pydaq.guis.system_identification_settings_widget import SysIdentConfig_W


def test_editor_excludes_invalid_model_dimensions_and_shares(qtbot):
    dialog = SysIdentConfig_W()
    qtbot.addWidget(dialog)
    ui = dialog.ui
    assert (ui.perc_data_val_in.minimum(), ui.perc_data_val_in.maximum()) == (1, 99)
    for lag in (ui.inp_lag_sysid_in, ui.out_lag_sysid_in):
        assert (lag.minimum(), lag.maximum()) == (1, 999)
    assert ui.degree_sysid_in.minimum() == ui.num_inf_value_sysid_in.minimum() == 1


@pytest.mark.parametrize("board", [0, 1])
def test_identification_editor_title_in_each_workbench(qtbot, monkeypatch, board):
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    window.workbench.family.setCurrentIndex(board)
    window.workbench.buttons.button(3).click()

    def check(dialog):
        assert dialog.windowTitle() == "System Identification — Model Settings"
        return 0

    monkeypatch.setattr(SysIdentConfig_W, "exec", check)
    window.workbench.form.open_sysident_config()


def test_editor_loads_o2s_as_a_single_oos_choice(qtbot):
    from pydaq.system_identification import ESTIMATORS, SystemIdentification

    editor = SysIdentConfig_W()
    qtbot.addWidget(editor)
    model = SystemIdentification(
        selection_method="o2s", method_options={"max_search_depth": 5}, ext_lsq=False
    )
    editor.load(model._comparison_settings(None), ESTIMATORS)
    assert editor.method.findData("o2s") == -1
    assert editor.method.currentText() == "OOS (O2S)"
    assert editor.settings()["selection_method"] == "oos"
    assert editor.settings()["method_options"]["max_search_depth"] == 5


def test_editor_changes_method_without_applying_inactive_values(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from pydaq.system_identification import ESTIMATORS, SystemIdentification

    editor = SysIdentConfig_W()
    qtbot.addWidget(editor)
    model = SystemIdentification(
        degree=1,
        ext_lsq=False,
        selection_method="uofr",
        method_options={"modulating_function": "gaussian", "gaussian_sigma": 0.8},
    )
    editor.load(model._comparison_settings(None), ESTIMATORS)
    assert editor.settings()["method_options"]["gaussian_sigma"] == 0.8
    editor.method_fields["gaussian_sigma"][1].setText("bad")
    assert not editor.apply.isEnabled()
    editor.method.setCurrentIndex(editor.method.findData("merr"))
    assert "static curve" in editor.context.text()
    path = str(tmp_path / "curve.dat")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (path, ""))
    editor._choose_static_curve()
    assert editor.settings()["merr_static_curve"] == path
    editor.basis.setCurrentIndex(editor.basis.findData("legendre"))
    assert not editor.apply.isEnabled()
    editor.method.setCurrentIndex(editor.method.findData("frols"))
    editor.basis_ensemble.setChecked(True)
    assert editor.settings()["basis_options"] == {"include_bias": True, "ensemble": True}
    editor.basis.setCurrentIndex(editor.basis.findData("bilinear"))
    assert "degree 2" in editor.context.text()
    editor.ui.degree_sysid_in.setValue(2)
    assert editor.settings()["basis_options"] == {"include_bias": True}
    editor.family.setCurrentIndex(editor.family.findData("linear"))
    assert editor.settings()["degree"] == 1
    editor.family.setCurrentIndex(editor.family.findData("nonlinear"))
    assert editor.settings()["degree"] == 2
    editor.fourier_period.setText("bad")
    editor.aols_threshold.setText("bad")
    editor.apress_lambda.setText("bad")
    assert editor.apply.isEnabled()
    editor.method.setCurrentIndex(editor.method.findData("aols"))
    assert "threshold" in editor.context.text()
    editor.method.setCurrentIndex(editor.method.findData("frols"))
    editor.basis.setCurrentIndex(editor.basis.findData("fourier"))
    assert "Fourier" in editor.context.text()
    editor.fourier_period.setText("6.28")
    editor.ui.esti_sysid_in.setCurrentText("RidgeRegression")
    editor.estimator_fields["alpha"].setText("bad")
    assert not editor.apply.isEnabled()
    editor.estimator_fields["alpha"].setText(".03")
    assert editor.settings()["estimator_options"]["alpha"] == 0.03


def test_workbench_checks_effective_pwm_envelope_and_model_budget(qtbot, monkeypatch):
    from PySide6.QtCore import QSignalBlocker
    from PySide6.QtWidgets import QPushButton

    from pydaq.guis import multiobjective_identification as pareto
    from pydaq.guis import workbench as wb
    from pydaq.pydaq_global import PYDAQ_Global_GUI
    from pydaq.utils.static_identification import StaticCurve

    host = PYDAQ_Global_GUI()
    qtbot.addWidget(host)
    desk = host.workbench
    desk.buttons.button(3).click()
    form = desk.form
    form.Ts_in.setValue(0.04)
    form.sesh_dur_in.setValue(1)
    form.automatic_prbs = True
    assert "50 sample" in wb.identification_split_problem(form)
    form.sesh_dur_in.setValue(20)
    assert "Automatic PRBS" in wb._identification_samples(form)[2]
    form.automatic_prbs = False
    form.identification_options = dict(selection_method="aols", aols_terms=5000, aols_group_size=1)
    assert "AOLS can" in wb.identification_split_problem(form)
    form.identification_options["aols_terms"] = 1
    assert wb.identification_split_problem(form) is None
    form.identification_options = dict(selection_method="er")
    assert wb.identification_split_problem(form) is None
    form.identification_mode.setCurrentIndex(form.identification_mode.findData("live"))
    assert "FROLS or AOLS" in wb.identification_split_problem(form)
    form.identification_options = dict(selection_method="frols")
    with QSignalBlocker(form.excitation_combo):
        form.excitation_combo.setCurrentIndex(form.excitation_combo.findData("ternary"))
    form.excitation_settings.pop("ternary", None)
    form.multiobjective.setChecked(True)
    setup = pareto.ParetoSetup(StaticCurve.from_polynomial([0.0, 0.5], 0, 5, 12))
    ranges = []

    def configure(*args, excitation_range, **kwargs):
        ranges.append(excitation_range)
        return setup

    monkeypatch.setattr(pareto, "configure_pareto", configure)
    buttons = form.multiobjective.parentWidget().findChildren(QPushButton)
    configure_button = next(b for b in buttons if b.text().startswith("Pareto settings"))
    assert configure_button.isEnabled()
    configure_button.click()
    assert ranges == [None] and form.pareto_setup is setup
    assert "Configure" in wb.identification_split_problem(form)
    form.excitation_settings["ternary"] = dict(low=0.15, middle=1.0, high=4.1, hold=0.4, seed=1)
    configure_button.click()
    assert ranges[-1] == pytest.approx((7 * 5 / 255, 209 * 5 / 255))
    assert wb.identification_split_problem(form) is None
    form.excitation_settings["ternary"]["high"] = 6.0
    assert "output limits" in wb._identification_samples(form)[1]


def test_workbench_distinguishes_timer_rejection_from_an_invalid_validation_split():
    from types import SimpleNamespace

    from pydaq.guis import workbench as wb

    form = SimpleNamespace(
        Ts_in=SimpleNamespace(value=lambda: 1e-8),
        sesh_dur_in=SimpleNamespace(value=lambda: 4.0),
        save_time_in=SimpleNamespace(value=lambda: 0.0),
        identification_mode=SimpleNamespace(currentData=lambda: "fixed"),
        excitation_combo=SimpleNamespace(currentData=lambda: "ternary"),
        excitation_settings={"ternary": dict(low=1.0, middle=2.0, high=3.0, hold=0.4, seed=5)},
        perc_value=1,
    )
    assert "Arduino timer" in wb._identification_samples(form)[1]
    with pytest.raises(ValueError, match="period"):
        wb.identification_excitation_range(form)
    form.Ts_in.value = lambda: 0.1
    split, error, notice = wb._identification_samples(form)
    assert split is None and notice is None and "vary in both" in error
    form.perc_value = 50
    assert wb._identification_samples(form)[0] is not None
