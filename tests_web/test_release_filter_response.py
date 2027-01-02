"""Compare filter design and acquisition with the normalized v0.0.9 SciPy reference."""
import numpy as np
import pytest
from scipy import signal

from virtual_lab.sim_web.engine import WebSessionEngine


FIR_WINDOWS = {
    "Blackman": "blackman",
    "Hamming": "hamming",
    "Hann": "hann",
    "Bartlett-Hann": "barthann",
    "Kaiser": ("kaiser", 5.0),
    "Gauss": ("gaussian", 11 / 6),
}
MODES = ("lowpass", "highpass", "bandpass", "bandstop")
IIR_FAMILIES = ("Butterworth", "Chebyshev Type I", "Chebyshev Type II", "Elliptic")


def reference_iir(design, mode, cutoff):
    if design == "Butterworth":
        return signal.butter(4, cutoff, btype=mode)
    if design == "Chebyshev Type I":
        return signal.cheby1(4, 1.25, cutoff, btype=mode)
    if design == "Chebyshev Type II":
        return signal.cheby2(4, 45, cutoff, btype=mode)
    return signal.ellip(4, 1.25, 45, cutoff, btype=mode)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("kind,design", [("fir", n) for n in FIR_WINDOWS] + [("iir", n) for n in IIR_FAMILIES])
def test_filter_preview_matches_release_frequency_and_complex_response(kind, design, mode):
    fs = 250
    cutoff = [15, 40] if mode.startswith("band") else [20]
    normalized = np.asarray(cutoff) / (fs / 2)
    if kind == "fir":
        b, a = signal.firwin(11, normalized, window=FIR_WINDOWS[design], pass_zero=mode), [1]
    else:
        b, a = reference_iir(design, mode, normalized if len(normalized) > 1 else normalized[0])
    hz, measured_native = signal.freqz(b, a, worN=512, fs=fs)
    twin = WebSessionEngine().preview_filter(dict(
        ts=1 / fs, kind=kind, design=design, mode=mode, cutoff=cutoff, order=10 if kind == "fir" else 4,
        rp=1.25, rs=45,
    ))
    np.testing.assert_array_equal(twin["freq_hz"], hz)
    np.testing.assert_allclose(twin["mag_lin"] * np.exp(1j * np.deg2rad(twin["phase_deg"])),
                               measured_native, atol=1e-9, rtol=1e-9)


@pytest.mark.parametrize("board,channels", [("arduino", ["A0", "A3"]), ("nidaq", ["ai0", "ai1"])])
@pytest.mark.parametrize("family", IIR_FAMILIES)
def test_release_iir_coefficients_filter_all_captured_channels_without_resetting_at_batches(board, channels, family):
    engine = WebSessionEngine(board_family=board)
    fit = dict(kind="iir", design=family, mode="lowpass", cutoff=[20], order=4, rp=1.25, rs=45)
    header = engine.acquisition_start(dict(ts=.004, session_duration=.12, channels=channels, filter=fit))
    first = engine.acquisition_next(dict(session=header["session"], count=7))
    last = engine.acquisition_next(dict(session=header["session"], count=header["total"] - 7))
    b, a = reference_iir(family, "lowpass", 20 * header["period"] * 2)
    for channel in channels:
        raw = first["channels"][channel] + last["channels"][channel]
        actual = first["channels_filtered"][channel] + last["channels_filtered"][channel]
        expected = signal.lfilter(b, a, raw)
        assert max(raw) > 0
        np.testing.assert_allclose(actual, expected, atol=1e-10, rtol=1e-10)
        np.testing.assert_allclose(last["result"]["channels_filtered"][channel], expected, atol=1e-10, rtol=1e-10)
