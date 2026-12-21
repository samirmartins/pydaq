import pytest

from pydaq.get_model import GetModel
from pydaq.guis.prbs_config_widget import PRBSConfig_W
from pydaq.guis.prbs_designer import _PRBSDesignDialog
from pydaq.pydaq_global import PYDAQ_Global_GUI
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
        assert not dialog.auto_design.isChecked()
        assert dialog.ui.prbs_bits_in.isEnabled()
        dialog.auto_design.setChecked(True)
        assert not dialog.ui.prbs_bits_in.isEnabled()
        assert not dialog.ui.prbs_tb_var_in.isEnabled()
        assert not dialog.low_in.isHidden()
        assert "step" in dialog.context.text().lower()
        dialog.auto_design.setChecked(False)
        assert dialog.ui.prbs_bits_in.value() == 7
        assert dialog.ui.prbs_tb_var_in.value() == 4
        dialog.auto_design.setChecked(True)
        dialog.low_in.setValue(1)
        dialog.high_in.setValue(4)
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(_PRBSDesignDialog, "exec", lambda dialog: pytest.fail("A nested designer opened"))
    monkeypatch.setattr(PRBSConfig_W, "exec", apply)
    form.open_sig_config()
    assert form.automatic_prbs and (form.prbs_low, form.prbs_high) == (1, 4)
    experiment = GetModel()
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
    model = GetModel()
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
    form.Ts_in.setValue(0.04)

    class CompactPreview(PRBSConfig_W):
        def exec(self):
            self.resize(760, 480)
            self.show()
            qtbot.waitUntil(self.isVisible)
            self.layout().activate()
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
