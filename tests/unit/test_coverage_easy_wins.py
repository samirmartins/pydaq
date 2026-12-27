"""Targeted unit tests for high-value edge cases in utility and dialog modules."""

import math
from types import SimpleNamespace

import numpy as np
import pytest


def test_prbs_design_edge_cases():
    from pydaq.utils.prbs_design import (
        _fallback_prbs,
        _round_period,
        design_prbs,
        prbs_record,
        suggest_prbs_timing,
    )

    assert _round_period(0.0) == 0.0
    assert math.isnan(_round_period(float("nan")))
    assert _round_period(0.012) == pytest.approx(0.02)

    # Tiny available duration forces fallback to minimum register order.
    tiny = _fallback_prbs(0.05, 0.2, 0.05, 0.05, periods=1, min_period_samples=1)
    assert tiny.bits == 3 and tiny.samples_per_bit == 1

    # prbs_record records live model_interval when a window slice is provided.
    plan = design_prbs(0.05, 0.15, 0.01, 2.0, periods=1, min_period_samples=7)
    window = SimpleNamespace(offset=5, end=20)
    record = prbs_record(
        plan, seed=7, low=0.0, high=5.0, acquired=40, expected=40, live=(0, 0, window)
    )
    assert record["model_interval"] == [5, 25]

    # suggest_prbs_timing reports multi-period duration suggestion cleanly.
    suggestion = suggest_prbs_timing(0.2, 0.8, 0.05, 1.0, periods=2)
    assert suggestion.needs_suggestion and "2 complete PRBS periods" in suggestion.reason


def test_arduino_calibration_save_cleanup_and_write_error(tmp_path, monkeypatch):
    from pydaq.utils import arduino_calibration as cal

    fake_port = SimpleNamespace(
        device="COM9", serial_number="SN-123", vid=0x2341, pid=0x0043, location="1-1"
    )
    monkeypatch.setattr(cal.serial.tools.list_ports, "comports", lambda: [fake_port])
    monkeypatch.setattr(cal, "directory", lambda: tmp_path)
    cfg = {
        "port": "COM9",
        "board": "UNO",
        "inputs": [0],
        "outputs": [],
        "baud": 500000,
        "profile": "precision",
        "load": "get",
    }

    assert cal.save(cfg, 100.0, 120.0) is True
    assert cal.read(cfg)["recommended_us"] == 120.0

    # Saving None peak/recommended unlinks the cached calibration file.
    assert cal.save(cfg, None, None) is False
    assert cal.read(cfg) is None

    # Unwritable cache path warns and returns False instead of crashing.
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("file", encoding="utf-8")
    monkeypatch.setattr(cal, "directory", lambda: blocker)
    with pytest.warns(UserWarning, match="Could not save Arduino calibration"):
        assert cal.save(cfg, 100.0, 120.0) is False


def test_prbs_config_dialog_close_dialog(qtbot):
    from pydaq.guis.prbs_config_widget import PRBSConfig_W

    dialog = PRBSConfig_W()
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.isVisible()
    dialog.close_dialog()
    assert not dialog.isVisible()


def test_static_identification_edge_validations():
    from pydaq.utils.static_identification import StaticSweepSettings

    with pytest.raises(ValueError, match="Settling time"):
        StaticSweepSettings(auto_hold=True).with_settling_time(0.0, 0.05)

    sweep = StaticSweepSettings(
        low=1.0, high=4.0, points=4, min_hold=0.2, max_hold=1.0, return_sweep=False
    ).plan(0.05, arduino=False)
    t = 0.0
    while not sweep.done:
        level = float(sweep.current)
        for _ in range(12):
            sweep.observe(t, level, 0.5 * level)
            t += 0.05
            if sweep.ready:
                break
        if not sweep.done:
            sweep.advance()
    with pytest.raises(ValueError, match="return sweep"):
        sweep.curve("descending")


def test_prbs_step_mixed_rail_saturation_and_unpersisted_plateau():
    from pydaq.utils.prbs_step import SettledStep

    detector = SettledStep(window=3, resolution=0.01, limits=(0.0, 5.0))
    t = np.arange(15) * 0.05
    u = np.array([0.0] * 5 + [5.0] * 10)
    # Alternating between lower and upper rails triggers generic rail saturation message.
    y_mixed = np.array([2.5] * 5 + [0.0, 5.0] * 5)
    with pytest.raises(ValueError, match="saturated at an input limit"):
        detector.plateau_start(t, u, y_mixed)

    # Slow ramp followed by 3*window settled samples where plateau < 4x rise time.
    t_slow = np.arange(30) * 0.05
    u_slow = np.array([0.0] * 5 + [5.0] * 25)
    y_slow = np.concatenate(([1.0] * 5, np.linspace(1.0, 2.0, 16), [2.0] * 9))
    assert detector.plateau_start(t_slow, u_slow, y_slow) is None
    assert "persist" in detector.reason


def test_multiobjective_static_branch_cancellation():
    from pydaq.utils.multiobjective_identification import _static_branch
    from pydaq.utils.offline_identification import SearchCancelled

    with pytest.raises(SearchCancelled):
        _static_branch(object(), [1.0, 2.0], anchor=0.5, incl_gain=False, cancelled=lambda: True)
