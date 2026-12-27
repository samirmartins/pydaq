"""Step acquisition and recording reuse in the DDC designer."""

from types import SimpleNamespace

import numpy as np
import pytest
from PySide6 import QtWidgets as W

from pydaq.guis.prbs_designer import _PRBSDesignDialog, open_workbench_step
from pydaq.pydaq_global import PYDAQ_Global_GUI


def test_load_and_reuse_step_then_override_dynamics(qtbot, tmp_path, errors):
    editor = _PRBSDesignDialog(0.04, 30, periods=1)
    qtbot.addWidget(editor)
    editor.load_recording()
    assert errors and not editor.apply.isEnabled()

    t = np.arange(301) * 0.04
    u = (t >= 1).astype(float)
    y = 2 * (1 - np.exp(-np.maximum(t - 1, 0) / 1.2))
    for name, data in (("time", t), ("input", u), ("output", y)):
        np.savetxt(tmp_path / (name + ".dat"), data)
    editor.load_recording()
    assert editor.selection.tau == pytest.approx(1.2, abs=0.01)
    assert "Saved Step Response" in editor.context.text()
    plot = editor.fit_slot.itemAt(0).widget()
    np.testing.assert_allclose(plot.curve("measured").getData()[1], y)
    np.testing.assert_allclose(plot.curve("fit").getData()[1], y, atol=0.01)

    clock = SimpleNamespace(
        valid=True, events=[(25, 1000000)], first_pair=0, pairs=lambda n: (u, None)
    )
    step = SimpleNamespace(
        channels=["A0"],
        ao_channels=["3"],
        com_port="COM2",
        ni_timing=None,
        timing=clock,
        time_var={"A0": t},
        output={"A0": y},
    )
    host = SimpleNamespace(workbench=True, prbs_step=step)
    target = ("arduino", "COM1", "A0", "3", "")
    editor.offer_session_step(host, target)
    reuse = next(b for b in editor.findChildren(W.QPushButton) if b.text().startswith("Use last"))
    reuse.click()
    assert "same device" in errors[-1]
    assert editor.source == "Saved Step Response"
    step.com_port = "COM1"
    reuse.click()
    assert editor.selection.source == "Session Step Response"
    assert editor.fit_slot.count() == 1
    editor.tau.setValue(0.001)
    assert not editor.apply.isEnabled() and editor.fit_slot.count() == 0
    editor.tau.setValue(1)
    assert editor.selection.estimate is None
    editor.open_step.click()
    assert editor.step_requested and not editor.result()


@pytest.mark.parametrize(
    "board,device,ai,ao,terminal",
    [
        ("arduino", "COM1", "A0", "D3", ""),
        ("nidaq", "Dev2", "Dev2/ai1", "Dev2/ao0", "RSE"),
        ("arduino", "COM1", "missing", "D3", ""),
    ],
)
def test_open_step_preserves_channels_or_clears_the_device(
    qtbot, nidaq, board, device, ai, ao, terminal
):
    from fakes import FakeDevice

    nidaq.devices.append(FakeDevice("Dev2"))
    host = PYDAQ_Global_GUI()
    qtbot.addWidget(host)
    open_workbench_step(host, (board, device, ai, ao, terminal), 0.08)
    qtbot.waitUntil(lambda: host.workbench.buttons.checkedId() == 2)
    form = host.workbench.form
    assert form.Ts_in.value() == pytest.approx(0.08)
    if ai == "missing":
        assert form.device_combo.currentIndex() == -1
    else:
        assert form.device_combo.currentIndex() >= 0
        assert [a.text() for a in form.ai_actions if a.isChecked()] == [ai]
        assert [a.text() for a in form.ao_actions if a.isChecked()] == [ao]
        if terminal:
            assert form.device_combo.currentIndex() == 1
            assert form.terminal_config_combo.currentText() == terminal


@pytest.mark.parametrize(
    "event", [{"step_time_s": 0.191}, {"output_events_us": [[0, 0], [20, 191000]]}]
)
def test_saved_step_uses_confirmed_transition(qtbot, tmp_path, errors, event):
    import json

    editor = _PRBSDesignDialog(0.01, 10, periods=1)
    qtbot.addWidget(editor)
    t = np.arange(150) * 0.01
    y = 1 - np.exp(-np.maximum(t - 0.207, 0) / 0.044)
    for name, data in (("time", t), ("input", t >= 0.2), ("output", y)):
        np.savetxt(tmp_path / (name + ".dat"), data)
    timing = tmp_path / "timing.json"
    timing.write_text(
        json.dumps(dict(event, valid=True, complete=True, channels=["ai0"], unit="s"))
    )
    editor.load_recording()
    assert editor.estimate.delay == pytest.approx(0.016, abs=0.0001)
    timing.write_text(json.dumps(dict(event, valid=False)))
    editor.load_recording()
    assert errors
