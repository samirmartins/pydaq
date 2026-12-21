from datetime import datetime
from types import SimpleNamespace

import numpy as np
from PySide6 import QtWidgets as W

from pydaq.get_model import GetModel
from pydaq.utils.identification import IdentificationFit, IdentificationRecord
from pydaq.utils.live_identification import LiveHistory, LiveModel


def test_workbench_offers_live_and_fixed_identification(qtbot):
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    for index in (0, 1):
        desk.family.setCurrentIndex(index)
        desk.buttons.button(3).click()
        mode = desk.form.identification_mode
        assert isinstance(mode, W.QComboBox)
        assert mode.currentData() == "fixed"
        mode.setCurrentIndex(mode.findData("live"))
        assert mode.currentText() == "Live identification"


def test_live_plot_keeps_the_last_published_partitions_when_new_data_arrive(qtbot):
    from pydaq.guis.live_identification import LiveIdentificationWindow

    t = np.arange(32) * .05
    command, response = t % .3, np.sin(t)
    record = IdentificationRecord(command[:24], response[:24], t[:24], 0, 16, 24, (.05, "simulated"), None)
    model = SimpleNamespace(basis_function=SimpleNamespace(label="Polynomial"), info_criteria="aic",
                            max_lag=1, n_terms=2)
    published = LiveModel(record, IdentificationFit(model, response[16:24], .2, "frols"), {},
                          1, datetime.now())
    with LiveHistory() as history:
        history.append_chunk(t[:24], {"inp": command[:24], "out": response[:24]})
        window = LiveIdentificationWindow(GetModel(), history, {}, 30)
        qtbot.addWidget(window)
        window.render(published, "Model updated.")
        assert window.validation_band.getRegion() == (t[16], t[23])
        assert window.split_line.value() == t[16]
        assert "16 training" in window.summary.text() and "8 validation" in window.summary.text()
        history.append_chunk(t[24:], {"inp": command[24:], "out": response[24:]})
        window.render(published, "Settings pending.")
        assert window.validation_band.getRegion() == (t[16], t[23])
        assert window.split_line.value() == t[16]
        assert "8 awaiting fit" in window.summary.text()
        assert window.status.text() == "Settings pending."
