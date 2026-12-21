import pytest

from pydaq.guis.getmodel_sysconfig_arduino_widget import SysIdentConfig_W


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
