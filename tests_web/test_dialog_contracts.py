"""Characterize the desktop entry points that the browser must reproduce."""

import pytest
from PySide6 import QtWidgets as W


@pytest.mark.parametrize("board", [0, 1], ids=["arduino", "nidaq"])
def test_desktop_editor_contracts(qtbot, monkeypatch, board):
    from pydaq.guis.system_identification_settings_widget import SysIdentConfig_W
    from pydaq.pydaq_global import PYDAQ_Global_GUI
    from pydaq.system_identification import SystemIdentification

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    window.show()
    bench = window.workbench
    bench.family.setCurrentIndex(board)
    bench.form.yes_radio.click()
    editor = bench.form.filterWindow
    qtbot.addWidget(editor)
    assert editor.size().toTuple() == (900, 710)
    assert editor.save_button.text() == "Apply filter"
    editor.close()
    assert not bench.form.yes_radio.isChecked()

    bench.buttons.button(3).click()
    settings = []

    def inspect(dialog):
        qtbot.addWidget(dialog)
        dialog.show()
        settings.append(dialog.settings())
        if len(settings) == 1:
            assert (settings[0]["inp_lag"], settings[0]["out_lag"], settings[0]["degree"]) == (3, 3, 2)
        assert dialog.size().toTuple() == (870, 565)
        assert dialog.ui.perc_data_val_in.isEnabled() == (len(settings) == 1)
        buttons = {b.text() for b in dialog.findChildren(W.QPushButton) if b.isVisible()}
        expected = "Cancel" if len(settings) == 1 else "Load .syspy…"
        assert {"Apply", expected} <= buttons
        dialog.reject()
        return 0

    monkeypatch.setattr(SysIdentConfig_W, "exec", inspect)
    bench.form.open_sysident_config()
    SystemIdentification._compare_from_results(None, None, None, settings[0], window)
    assert len(settings) == 2
