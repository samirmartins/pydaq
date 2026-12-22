import pytest

from pydaq.guis.getmodel_sysconfig_arduino_widget import SysIdentConfig_W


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
