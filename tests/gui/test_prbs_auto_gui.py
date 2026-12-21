import pytest

from pydaq.get_model import GetModel
from pydaq.guis.prbs_config_widget import PRBSConfig_W
from pydaq.guis.prbs_designer import _PRBSDesignDialog
from pydaq.pydaq_global import PYDAQ_Global_GUI
from pydaq.utils.prbs_design import design_prbs


@pytest.mark.parametrize("board, extra", [(0, 2), (1, 0)])
def test_identification_applies_design_to_its_preview_and_preserves_cancel(qtbot, monkeypatch, board, extra):
    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    desk.family.setCurrentIndex(board)
    desk.buttons.button(3).click()
    form = desk.form
    form.Ts_in.setValue(0.04)
    form.sesh_dur_in.setValue(20)

    def design(dialog):
        dialog.tau.setValue(1.2)
        dialog.settling.setValue(4.8)
        assert dialog.apply.isEnabled()
        dialog.apply.click()
        return dialog.result()

    def apply(dialog):
        assert hasattr(dialog, "low_in") == bool(board)
        dialog.auto_design.click()
        assert not dialog.low_in.isHidden()
        assert len(dialog.preview.curve("prbs").getData()[1]) == 372 + extra
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(_PRBSDesignDialog, "exec", design)
    monkeypatch.setattr(PRBSConfig_W, "exec", apply)
    form.open_sig_config()
    assert (form.signal_bits, form.signal_var_tb) == (5, 6)
    original = form.prbs_selection

    def cancel(dialog):
        dialog.ui.prbs_bits_in.setValue(9)
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(PRBSConfig_W, "exec", cancel)
    form.open_sig_config()
    assert form.prbs_selection is original
    assert form.signal_bits == 5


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


def test_step_design_opens_the_existing_workbench_without_starting_hardware(qtbot, monkeypatch):
    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    desk.buttons.button(3).click()
    form = desk.form
    form.Ts_in.setValue(0.04)
    form.sesh_dur_in.setValue(20)
    form.device_combo.setCurrentIndex(form.device_combo.findData("COM1"))
    form.ai_channel_combo.setCurrentText("A0")
    form.ao_channel_combo.setCurrentText("D9")

    def open_step(dialog):
        assert dialog.open_step.isEnabled()
        dialog.open_step.click()
        return dialog.result()

    def open_auto(dialog):
        dialog.auto_design.click()
        return dialog.result()

    monkeypatch.setattr(_PRBSDesignDialog, "exec", open_step)
    monkeypatch.setattr(PRBSConfig_W, "exec", open_auto)
    previous = window.fetched_object
    form.open_sig_config()
    qtbot.waitUntil(lambda: desk.op.key == "step")
    assert desk.form.get_selected_ao() == ["D9"]
    assert desk.form.Ts_in.value() == pytest.approx(0.04)
    assert window.fetched_object is previous
