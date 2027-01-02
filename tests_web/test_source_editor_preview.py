"""Independent display and spectrum checks against the published source editors."""
import numpy as np
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.fixture(scope="module")
def qt_application():
    widgets = pytest.importorskip("PySide6.QtWidgets")
    return widgets.QApplication.instance() or widgets.QApplication([])


@pytest.mark.parametrize("family", ["arduino", "nidaq"])
@pytest.mark.parametrize("kind", [
    "prbs", "sine", "square", "aprbs", "multisine", "chirp",
    "band_limited_noise", "ternary", "double_pulse",
])
def test_source_editor_preview_agrees_with_release(qt_application, family, kind):
    from pydaq.guis.excitation_editor import _ExcitationEditor
    from pydaq.guis.signal_generation_sources import _SimpleWaveformEditor

    engine = WebSessionEngine()
    engine.select_board(family, **({"device": "Dev1"} if family == "nidaq" else {}))
    bounds = (0.0, 5.0)
    simple = kind in {"prbs", "sine", "square"}
    arduino = family == "arduino"
    common = (kind, 0.05, 10.0, bounds)
    reference = (_SimpleWaveformEditor(*common, arduino=arduino) if simple else
                 _ExcitationEditor(*common, pwm="round" if arduino else None))
    try:
        actual = engine.preview_signal_source(dict(kind=kind, ts=common[1], duration=common[2],
                                                   bounds=bounds, params=reference.parameters, source_editor=True,
                                                   output_channel="D3" if arduino else None))
        archive = reference.context.text().replace("<br>", "\n")
        assert actual["summary"] == archive
        assert actual["pwm_axis"] == arduino
        assert actual["nyquist_hz"] is None
        expected_wave = reference.samples if simple else reference.waveform.applied
        np.testing.assert_allclose(actual["applied"], expected_wave, atol=1e-14, rtol=0)
        if not simple and reference.spectrum is not None:
            freq, magnitude = reference.spectrum.getData()
            np.testing.assert_allclose(actual["freq_hz"], freq, atol=1e-14, rtol=0)
            np.testing.assert_allclose(actual["mag"], magnitude, atol=1e-14, rtol=0)
        else:
            assert actual["freq_hz"] == actual["mag"] == []
    finally:
        reference.close()
        reference.deleteLater()


def test_source_editor_reports_nyquist_without_losing_the_exact_timing():
    engine = WebSessionEngine()
    result = engine.preview_signal_source(dict(kind="sine", ts=0.05, duration=0.5,
                                                params={"frequency": 10.0}, source_editor=True))
    assert result["nyquist_hz"] == 10
    assert "10 Hz" in result["summary"]
    assert len(result["applied"]) == 10


def test_source_editor_shows_zero_crest_factor_when_the_rms_underflows():
    from virtual_lab.sim_web.source_editor import source_editor_preview

    result = source_editor_preview("ternary", 0.05, {}, np.asarray([-1e-200, 1e-200]), pwm_axis=False)
    assert "AC RMS: 0 V · Crest factor: 0" in result["summary"]


def test_source_editor_noise_reconstructs_the_odd_length_spectrum():
    engine = WebSessionEngine()
    result = engine.preview_signal_source(dict(kind="band_limited_noise", ts=0.05, duration=10.05,
                                                source_editor=True))
    wave = np.asarray(result["applied"])
    assert len(wave) == 201 and len(result["mag"]) == 100
    assert np.sum(np.square(result["mag"])) / 2 == pytest.approx(wave.var(), abs=1e-16)


def test_open_loop_and_identification_keep_the_optional_full_spectrum():
    engine = WebSessionEngine()
    cfg = dict(kind="aprbs", ts=0.05, duration=6.0, output_channel="D3")
    legacy = engine.preview_signal_source(cfg)
    editor = engine.preview_signal_source(dict(cfg, source_editor=True, include_optional_spectrum=True))
    assert editor["freq_hz"] == legacy["freq_hz"]
    assert editor["mag"] == legacy["mag"]
    assert editor["summary"].startswith("119 samples")
