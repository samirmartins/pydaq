"""Display data for the released signal-source editors without a Qt dependency."""

import numpy as np

from pydaq.utils.signals import supported_prbs_bits


_EFFECTIVE_LABELS = {
    "period": "Period (s)",
    "duration": "Sweep duration (s)",
    "hold": "Hold (s)",
    "min_hold": "Minimum hold (s)",
    "max_hold": "Maximum hold (s)",
    "lead": "Lead time (s)",
    "first": "First pulse duration (s)",
    "gap": "Gap (s)",
    "second": "Second pulse duration (s)",
    "tail": "Recovery time (s)",
}


def source_editor_preview(kind, period, params, values, *, pwm_axis, block_samples=None, effective=None):
    """Describe the preview, not the subsequently acquired or recorded signal."""
    low, high = values.min(), values.max()
    samples = len(values)
    freq_hz, magnitude = [], []
    nyquist = None
    if kind in {"prbs", "sine", "square"}:
        if kind == "prbs":
            first = (f"PRBS · {supported_prbs_bits(params['bits'])} bits · Tb={params['var_tb']} · "
                     f"{samples} samples ({samples * period:g} s)")
        else:
            freq = params["frequency"]
            if freq >= 0.5 / period:
                nyquist = 0.5 / period
            if kind == "sine":
                first = (f"Sine wave · {freq:g} Hz · {params['amplitude']:g} V amp · "
                         f"{params['bias']:g} V offset · {samples} samples")
            else:
                first = f"Square / PWM · {freq:g} Hz · {params['duty']:g}% duty · {samples} samples"
        if pwm_axis:
            is_binary = np.all((values == 0.0) | (values == 5.0))
            first += " · digital 0/5 V" if is_binary else " · PWM (0–255)"
        lines = [first, f"Output: {low:.4g} to {high:.4g} V"]
    else:
        ac = values - values.mean()
        rms = np.sqrt(np.mean(ac**2))
        crest = np.max(np.abs(ac)) / rms if rms else 0
        lines = [f"{samples} samples · {samples * period:g} s",
                 f"Output: {low:.6g} to {high:.6g} V",
                 f"AC RMS: {rms:.6g} V · Crest factor: {crest:.4g}"]
        if block_samples:
            lines.append(f"Block: {block_samples * period:g} s")
        for key, value in (effective or {}).items():
            lines.append(f"{_EFFECTIVE_LABELS[key]}: {value:.9g}")
        if kind in {"multisine", "band_limited_noise"}:
            count = block_samples or samples
            segment = values[:count]
            frequencies = np.fft.rfftfreq(count, period)
            amplitudes = 2 * np.abs(np.fft.rfft(segment - segment.mean())) / count
            if count % 2 == 0:
                amplitudes[-1] /= 2
            freq_hz, magnitude = frequencies[1:].tolist(), amplitudes[1:].tolist()
    return {
        "params": params,
        "applied": values.tolist(),
        "freq_hz": freq_hz,
        "mag": magnitude,
        "summary": "\n".join(lines),
        "pwm_axis": pwm_axis,
        "nyquist_hz": nyquist,
    }
