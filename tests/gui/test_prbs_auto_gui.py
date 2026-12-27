import pytest

from pydaq.guis.prbs_config_widget import PRBSConfig_W
from pydaq.guis.prbs_designer import _PRBSDesignDialog
from pydaq.pydaq_global import PYDAQ_Global_GUI
from pydaq.system_identification import SystemIdentification
from pydaq.utils.prbs_design import design_prbs


@pytest.mark.parametrize("board", [0, 1])
def test_identification_sets_up_the_step_in_the_prbs_dialog(qtbot, monkeypatch, board):
    from PySide6.QtWidgets import QCheckBox

    from pydaq.guis.gui_helpers import apply_identification_prbs

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    desk.family.setCurrentIndex(board)
    desk.buttons.button(3).click()
    form = desk.form
    form.Ts_in.setValue(0.04)
    form.sesh_dur_in.setValue(20)
    form.signal_bits, form.signal_var_tb = 7, 4

    def apply(dialog):
        assert isinstance(dialog.auto_design, QCheckBox)
        assert dialog.auto_design.isChecked()
        assert not dialog.ui.prbs_bits_in.isEnabled()
        assert not dialog.ui.prbs_tb_var_in.isEnabled()
        assert not dialog.low_in.isHidden()
        assert "step" in dialog.context.text().lower()
        dialog.auto_design.setChecked(False)
        assert dialog.ui.prbs_bits_in.isEnabled()
        assert dialog.ui.prbs_bits_in.value() == 7
        assert dialog.ui.prbs_tb_var_in.value() == 4
        dialog.auto_design.setChecked(True)
        dialog.low_in.setValue(1)
        dialog.high_in.setValue(4)
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(
        _PRBSDesignDialog, "exec", lambda dialog: pytest.fail("A nested designer opened")
    )
    monkeypatch.setattr(PRBSConfig_W, "exec", apply)
    form.open_sig_config()
    assert form.automatic_prbs and (form.prbs_low, form.prbs_high) == (1, 4)
    experiment = SystemIdentification()
    apply_identification_prbs(form, experiment)
    assert experiment.automatic_prbs and experiment.prbs_design is None

    def cancel(dialog):
        assert dialog.auto_design.isChecked()
        dialog.auto_design.setChecked(False)
        dialog.ui.prbs_bits_in.setValue(9)
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(PRBSConfig_W, "exec", cancel)
    form.open_sig_config()
    assert form.automatic_prbs and form.signal_bits == 7


def test_identification_uses_two_complete_periods_after_alignment():
    model = SystemIdentification()
    model.prbs_design = design_prbs(1.2, 4.8, 0.04, 20, periods=2)
    model.prbs_bits, model.var_tb = 5, 6
    model.session_duration = 20
    model.start_save_time = 0
    assert model._prbs_sample_count(0.04, arduino=True) == 374
    assert model._prbs_sample_count(0.04) == 372
    assert model._identification_endpoints(372, 0) == (186, 372)
    with pytest.raises(ValueError, match="complete PRBS periods"):
        model._identification_endpoints(371, 0)
    with pytest.raises(ValueError, match="sample period"):
        model._prbs_sample_count(0.05)
    model.start_save_time = 1
    assert model._prbs_sample_count(0.04, arduino=True) == 399


def test_manual_prbs_preview_fits_a_compact_window(qtbot):
    from PySide6.QtWidgets import QPushButton

    from pydaq.guis.gui_helpers import open_prbs_config_dialog

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    window.workbench.buttons.button(3).click()
    form = window.workbench.form
    form.automatic_prbs = False
    form.Ts_in.setValue(0.04)

    class CompactPreview(PRBSConfig_W):
        def exec(self):
            self.resize(760, 480)
            self.show()
            qtbot.waitUntil(self.isVisible)
            self.layout().activate()
            assert self.preview.panel("prbs").getAxis("right").isVisible()
            assert 135 <= self.preview.height() <= 200
            assert self.preview.mapTo(self, self.preview.rect().bottomLeft()).y() < 420
            before = self.preview.curve("prbs").getData()[1].copy()
            self.ui.prbs_tb_var_in.setValue(4)
            assert self.preview.curve("prbs").opts["stepMode"] == "right"
            assert (self.preview.curve("prbs").getData()[1] != before).any()
            for action in (self.cancel_button, self.findChild(QPushButton, "applySettings")):
                assert action.isVisible()
                assert self.rect().contains(action.mapTo(self, action.rect().bottomRight()))
            self.reject()
            return self.result()

    open_prbs_config_dialog(form, CompactPreview)


def test_prbs_preview_blocks_invalid_timing_and_indistinct_pwm_levels(qtbot):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QPushButton

    from pydaq.guis.gui_helpers import open_prbs_config_dialog

    form = SimpleNamespace(
        excitation_combo=SimpleNamespace(currentData=lambda: "prbs"),
        signal_bits=5,
        signal_seed=101,
        signal_var_tb=1,
        Ts_in=SimpleNamespace(value=lambda: 0.0),
        sesh_dur_in=SimpleNamespace(value=lambda: 1.0),
    )

    class InvalidPreview(PRBSConfig_W):
        def exec(self):
            qtbot.addWidget(self)
            apply = self.findChild(QPushButton, "applySettings")
            assert "positive sample period" in self.context.text()
            self.auto_design.setChecked(True)
            assert not apply.isEnabled() and "duration" in self.context.text()
            self.high_in.setValue(0.01)
            assert not apply.isEnabled() and "distinct applied levels" in self.context.text()
            self.high_in.setValue(1.0)
            assert not apply.isEnabled() and "duration" in self.context.text()
            return 0

    open_prbs_config_dialog(form, InvalidPreview)
    assert not getattr(form, "automatic_prbs", False)


def test_identification_needs_a_configured_signal_and_isolates_the_parameters():
    from types import SimpleNamespace

    from pydaq.guis.gui_helpers import apply_identification_prbs

    form = SimpleNamespace(
        multiobjective=SimpleNamespace(isChecked=lambda: True),
        pareto_setup=None,
        excitation_combo=SimpleNamespace(currentData=lambda: "aprbs"),
        excitation_settings={},
    )
    experiment = SystemIdentification()
    with pytest.raises(ValueError, match="static curve"):
        apply_identification_prbs(form, experiment)
    form.pareto_setup = object()
    with pytest.raises(ValueError, match="selected excitation"):
        apply_identification_prbs(form, experiment)
    form.excitation_settings["aprbs"] = {"seed": 12}
    apply_identification_prbs(form, experiment)
    form.excitation_settings["aprbs"]["seed"] = 13
    assert experiment.pareto_setup is form.pareto_setup
    assert experiment.excitation_kind == "aprbs"
    assert experiment.excitation_parameters == {"seed": 12}


def test_auto_prbs_progress_dialog_updates_stage_curves_and_cancellation(qtbot):
    import numpy as np

    from pydaq.guis.prbs_designer import AutoPRBSProgressDialog

    dialog = AutoPRBSProgressDialog()
    qtbot.addWidget(dialog)
    assert not dialog.cancelled
    dialog.set_stage("Step 1 of 3 · Measuring step response…", 35)
    assert "Measuring step" in dialog.stage_label.text()
    assert dialog.progress.value() == 35

    t = np.linspace(0, 1, 10)
    dialog.update_step(t, np.ones(10) * 5.0, np.linspace(0, 3.0, 10))
    x_out, y_out = dialog.plot.curve("out").getData()
    assert len(x_out) == 10 and y_out[-1] == pytest.approx(3.0)

    dialog.cancel_button.click()
    assert dialog.cancelled


def test_auto_prbs_progress_dialog_aligns_step_edge_to_preceding_sample(qtbot):
    import numpy as np

    from pydaq.guis.prbs_designer import AutoPRBSProgressDialog

    dialog = AutoPRBSProgressDialog()
    qtbot.addWidget(dialog)
    t_read = np.array([0.00, 0.01, 0.02, 0.03])
    u_in = np.array([0.0, 0.0, 5.0, 5.0])
    y_out = np.array([0.0, 0.0, 1.1, 2.0])
    t_write = np.array([0.0, 0.0, 0.01014, 0.01014])

    dialog.update_step(t_read, u_in, y_out, inp_times=t_write)
    x_in, y_in = dialog.plot.curve("inp").getData()
    step_x = x_in[np.argmax(y_in > 0)]
    assert step_x == pytest.approx(0.01)


def test_prbs_timing_suggestion_dialog_reports_choices_and_returns_decision(qtbot):
    from pydaq.guis.prbs_designer import PRBSTimingSuggestionDialog
    from pydaq.utils.prbs_design import suggest_prbs_timing

    suggestion = suggest_prbs_timing(0.28, 1.12, 0.05, 5.0, periods=2)
    dialog = PRBSTimingSuggestionDialog(0.28, 1.12, 0.05, 5.0, suggestion)
    qtbot.addWidget(dialog)
    assert dialog.table.rowCount() == 3
    assert "0.28" in dialog.header_label.text()

    dialog.accept_suggested_button.click()
    assert dialog.choice == "suggested"

    dialog2 = PRBSTimingSuggestionDialog(0.28, 1.12, 0.05, 5.0, suggestion)
    qtbot.addWidget(dialog2)
    dialog2.keep_button.click()
    assert dialog2.choice == "keep"

    dialog3 = PRBSTimingSuggestionDialog(0.28, 1.12, 0.05, 5.0, suggestion, show_duration=False)
    qtbot.addWidget(dialog3)
    assert dialog3.table.rowCount() == 2
    dialog3.cancel_button.click()
    assert dialog3.choice == "cancel"

    one_sample = suggest_prbs_timing(0.0467, 0.1499, 0.0100005, 3.0, periods=1)
    dialog4 = PRBSTimingSuggestionDialog(0.0467, 0.1499, 0.0100005, 3.0, one_sample)
    qtbot.addWidget(dialog4)
    prbs_text = dialog4.table.item(2, 2).text()
    assert "1 sample (" in prbs_text and "1 samples" not in prbs_text
    assert dialog4.width() >= 620


def test_arduino_pwm_axis_enabled_on_auto_prbs_progress_and_pid_control_dialogs(qtbot):
    from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog
    from pydaq.guis.prbs_designer import AutoPRBSProgressDialog

    prog_ard = AutoPRBSProgressDialog(show_pwm_axis=True)
    qtbot.addWidget(prog_ard)
    assert prog_ard.plot.panel("step").getAxis("right").isVisible()

    prog_ni = AutoPRBSProgressDialog(show_pwm_axis=False)
    qtbot.addWidget(prog_ni)
    assert not prog_ni.plot.panel("step").getAxis("right").isVisible()

    pid_ard = PID_Control_Window_Dialog()
    qtbot.addWidget(pid_ard)
    pid_ard.check_board("arduino", "COM3", ["D9"], ["A0"], None, False)
    assert pid_ard.plot_widget.panel("control").getAxis("right").isVisible()

    pid_sim = PID_Control_Window_Dialog()
    qtbot.addWidget(pid_sim)
    pid_sim.check_board("arduino", "COM3", ["D9"], ["A0"], None, True)
    assert not pid_sim.plot_widget.panel("control").getAxis("right").isVisible()
