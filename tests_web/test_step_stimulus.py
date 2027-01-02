"""Open-Loop stimulus parity: step, sine, square and excitation waveforms."""

import numpy as np
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine, _build_stimulus_array


def test_legacy_step_is_default():
    series, summary, kind = _build_stimulus_array({"u_init": 0.0, "u_final": 3.0, "step_time": 1.0}, 0.1, 20, "arduino")
    assert kind == "step"
    assert np.all(series[:10] == 0.0) and np.all(series[10:] == 3.0)


def test_sine_defaults_stay_within_arduino_bounds():
    series, _, kind = _build_stimulus_array({"stimulus_kind": "sine"}, 0.1, 100, "arduino")
    assert kind == "sine"
    assert series.min() >= 0.0 and series.max() <= 5.0
    # Arduino custom stimuli are quantized to the 8-bit PWM grid.
    assert np.allclose(series * 255.0 / 5.0, np.round(series * 255.0 / 5.0))


def test_sine_rejects_out_of_bounds_amplitude():
    with pytest.raises(ValueError):
        _build_stimulus_array({"stimulus_kind": "sine", "stimulus_params": {"bias": 2.5, "amplitude": 9.0}}, 0.1, 10, "arduino")


def test_square_duty_cycle():
    series, _, kind = _build_stimulus_array(
        {"stimulus_kind": "square", "stimulus_params": {"frequency": 1.0, "duty": 20.0, "low": 0.0, "high": 5.0}}, 0.1, 20, "arduino"
    )
    assert kind == "square"
    assert np.count_nonzero(series == 5.0) == 4  # 20% duty over two 1 Hz periods


def test_excitation_kind_routes_through_generator():
    series, _, kind = _build_stimulus_array({"stimulus_kind": "prbs", "stimulus_params": {"seed": 7}}, 0.1, 50, "arduino")
    assert kind == "prbs" and len(series) == 50


def test_preview_and_run_report_stimulus():
    engine = WebSessionEngine()
    preview = engine.preview_step_stimulus({"stimulus_kind": "sine", "ts": 0.1, "session_duration": 2.0})
    assert preview["stimulus_kind"] == "sine" and len(preview["input"]) == 20
    result = engine.run_step_response({"stimulus_kind": "sine", "ts": 0.1, "session_duration": 2.0})
    assert result["stimulus_kind"] == "sine" and result["zn"] is None
    step = engine.run_step_response({"ts": 0.1, "session_duration": 2.0})
    assert step["stimulus_kind"] == "step" and step["zn"] is not None


@pytest.mark.parametrize("kind,params,error", [
    ("step", {"u_final": 6}, "within"),
    ("sine", {"frequency": 0}, "Frequency"),
    ("sine", {"amplitude": -1}, "Amplitude"),
    ("square", {"frequency": -1}, "Frequency"),
    ("square", {"duty": 101}, "Duty cycle"),
    ("square", {"low": 4, "high": 2}, "levels"),
])
def test_invalid_stimulus_is_rejected(kind, params, error):
    with pytest.raises(ValueError, match=error):
        _build_stimulus_array(dict(stimulus_kind=kind, stimulus_params=params), .1, 20, "arduino")


@pytest.mark.parametrize("duty,level", [(0, -2), (100, 3)])
def test_nidaq_square_extremes(duty, level):
    cfg = dict(stimulus_kind="square", stimulus_params=dict(duty=duty, low=-2, high=3))
    signal, _, _ = _build_stimulus_array(cfg, .1, 20, "nidaq")
    np.testing.assert_array_equal(signal, np.full(20, level))


def test_nidaq_sine_preserves_bipolar_values():
    cfg = dict(stimulus_kind="sine", stimulus_params=dict(frequency=1, amplitude=2, bias=0))
    signal, _, _ = _build_stimulus_array(cfg, .25, 4, "nidaq")
    np.testing.assert_allclose(signal, [0, 2, 0, -2], atol=1e-12)


@pytest.mark.parametrize("board,levels", [("arduino", {0., 5.}), ("nidaq", {-10., 10.})])
def test_prbs_uses_voltage_levels_not_sample_times(board, levels):
    signal, _, _ = _build_stimulus_array(dict(stimulus_kind="prbs"), .05, 120, board)
    assert set(signal) == levels
