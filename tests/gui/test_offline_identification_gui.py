import numpy as np
import pytest

from pydaq.get_model import GetModel
from pydaq.utils.identification import IdentificationRecord


@pytest.fixture
def recording():
    u = np.random.default_rng(7).uniform(-.4, .4, 120)
    y = np.r_[0, .6 * u[:-1]]
    return IdentificationRecord(u, y, np.arange(len(u)) * .04, 0, 90, len(u), (.04, "simulation"), None)


def test_workbench_can_plan_offline_search_before_collecting(qtbot):
    from pydaq.guis.gui_helpers import apply_identification_prbs
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    desk.buttons.button(3).click()
    form = desk.form
    form.offline_selection.setChecked(True)
    experiment = GetModel()
    apply_identification_prbs(form, experiment)
    assert experiment.offline_search


def test_offline_dialog_runs_one_search_and_flags_reopening(qtbot, recording):
    from pydaq.guis.offline_identification import OfflineIdentificationWindow

    experiment = GetModel(degree=1, inp_lag=1, out_lag=1, ext_lsq=False)
    window = OfflineIdentificationWindow(experiment, recording, {}, previously_seen=False)
    qtbot.addWidget(window)
    window.show()
    assert "72 training / 24 validation / 24 test" in window.preview.text()
    window.start.click()
    qtbot.waitUntil(lambda: window.result_data is not None, timeout=10000)
    assert "Reserved test RRSE" in window.test_label.text()
    assert window.ranking.rowCount() > 0
    experiment._offline_seen = True
    reopened = OfflineIdentificationWindow(experiment, recording, {}, previously_seen=False)
    qtbot.addWidget(reopened)
    assert "Exploratory" in reopened.independence.text()


def test_unreadable_merr_curve_only_rejects_merr_candidates(qtbot, recording, tmp_path):
    from pydaq.guis.offline_identification import OfflineIdentificationWindow

    experiment = GetModel(degree=1, inp_lag=1, out_lag=1, ext_lsq=False, selection_method="merr",
                          merr_static_curve=str(tmp_path / "missing.csv"))
    window = OfflineIdentificationWindow(experiment, recording, experiment._comparison_settings(None),
                                         previously_seen=False)
    qtbot.addWidget(window)
    window.start.click()
    qtbot.waitUntil(lambda: not window.timer.isActive(), timeout=10000)
    result = window.result_data
    assert result is not None
    assert result.ranked[0].settings["selection_method"] == "frols"
    assert len(result.rejected) == 1
    assert "MERR static curve" in result.rejected[0][1]


def test_offline_dialog_rejects_two_prbs_periods_without_fitting(qtbot, recording):
    from dataclasses import replace
    from pydaq.guis.offline_identification import OfflineIdentificationWindow

    window = OfflineIdentificationWindow(GetModel(), replace(recording, block_samples=60), {}, previously_seen=False)
    qtbot.addWidget(window)
    assert not window.start.isEnabled()
    assert "2 complete excitation blocks" in window.preview.text()
