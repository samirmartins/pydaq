"""Signal source selector, waveform generators, and parameter editor for Signal Generation."""

import numpy as np
from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt

from ..utils.excitation import prepare_excitation
from ..utils.signals import Signal
from ..utils.timing import sample_count
from .excitation_editor import (
    EXCITATION_LABELS,
    _ExcitationEditor,
)
from .excitation_editor import (
    _defaults as _excitation_defaults,
)
from .presentation import editor_layout, style_dialog
from .realtime_plot import RealtimePlotWidget

SIGNAL_SOURCE_LABELS = {
    "file": "Data file (.dat)",
    "prbs": "PRBS",
    "aprbs": "APRBS",
    "multisine": "Multisine",
    "chirp": "Chirp",
    "band_limited_noise": "Band-limited noise",
    "ternary": "Ternary PRS",
    "double_pulse": "Double pulse",
    "sine": "Sine wave",
    "square": "Square / PWM",
}

_EXCITATION_KINDS = tuple(k for k in EXCITATION_LABELS if k != "prbs")

_SIMPLE_FIELD_LABELS = {
    "bits": "PRBS bits",
    "var_tb": "Samples per bit (Tb_var)",
    "seed": "Seed",
    "low": "Low level (V)",
    "high": "High level (V)",
    "frequency": "Frequency (Hz)",
    "amplitude": "Amplitude (V)",
    "bias": "Offset / bias (V)",
    "phase": "Phase (degrees)",
    "duty": "Duty cycle (%)",
}


def install_signal_source_menu(owner, combo):
    """Populate a Signal Generation source selector combo box."""
    owner.signal_source_combo = combo
    owner.signal_source_settings = {}
    combo.setAccessibleName("Signal source")
    combo.clear()
    for key, label in SIGNAL_SOURCE_LABELS.items():
        combo.addItem(label, key)


def default_source_parameters(kind, sample_period, duration, bounds):
    """Return sensible default parameters for a built-in Signal Generation waveform."""
    low, high = float(bounds[0]), float(bounds[1])
    if kind in _EXCITATION_KINDS:
        return _excitation_defaults(kind, sample_period, duration, (low, high))
    if kind == "prbs":
        return dict(bits=6, var_tb=1, seed=101, low=low, high=high)
    if kind == "sine":
        span = high - low
        period = max(duration / 3.0, 4.0 * max(sample_period, 1e-6))
        return dict(
            frequency=round(1.0 / period, 6),
            amplitude=round(span / 2.5, 6),
            bias=round((low + high) / 2.0, 6),
            phase=0.0,
        )
    if kind == "square":
        period = max(duration / 4.0, 4.0 * max(sample_period, 1e-6))
        return dict(
            frequency=round(1.0 / period, 6),
            duty=50.0,
            low=low,
            high=high,
        )
    raise ValueError(f"Unsupported signal source: {kind}")


def _quantize_arduino_pwm(values):
    arr = np.asarray(values, dtype=np.float64)
    if np.all((arr == 0.0) | (arr == 5.0)):
        return arr
    return np.round(np.clip(arr / 5.0, 0.0, 1.0) * 255.0) * (5.0 / 255.0)


def generate_source_waveform(
    kind, sample_period, duration, bounds, params=None, *, arduino=False, unit="V"
):
    """Generate a 1D waveform array and human-readable summary for Signal Generation."""
    if sample_period <= 0 or not np.isfinite(sample_period):
        raise ValueError("Sample period must be a positive finite number.")
    if duration <= 0 or not np.isfinite(duration):
        raise ValueError("Session duration must be a positive finite number.")
    low, high = float(bounds[0]), float(bounds[1])
    if low >= high:
        level = "voltage" if unit == "V" else "level"
        raise ValueError(f"Output minimum {level} must be strictly less than maximum {level}.")

    cfg = dict(default_source_parameters(kind, sample_period, duration, (low, high)))
    if params:
        cfg.update(params)

    # Generation holds each sample for one period and excludes the endpoint.
    n_samples = max(2, sample_count(duration, sample_period) - 1)
    label = SIGNAL_SOURCE_LABELS[kind]

    if kind in _EXCITATION_KINDS:
        wave = prepare_excitation(
            kind,
            sample_period,
            duration,
            cfg,
            (low, high),
            pwm="round" if arduino else None,
        )
        samples = np.asarray(
            wave.applied if wave.applied is not None else wave.values, dtype=np.float64
        )
        summary = (
            f"{label} · {len(samples)} samples ({len(samples) * sample_period:g} s) · "
            f"{float(samples.min()):.3g}–{float(samples.max()):.3g} {unit}"
        )
    elif kind == "prbs":
        bits = int(cfg["bits"])
        var_tb = int(cfg["var_tb"])
        seed = int(cfg["seed"])
        sig_low, sig_high = float(cfg["low"]), float(cfg["high"])
        if bits < 3 or bits > 23:
            raise ValueError("PRBS bits must be between 3 and 23.")
        if var_tb < 1:
            raise ValueError("Samples per bit (Tb_var) must be at least 1.")
        if sig_low < low or sig_high > high or sig_low >= sig_high:
            raise ValueError(
                f"PRBS levels must be within [{low:g}, {high:g}] {unit} with low < high."
            )
        sig = Signal(bits, seed, var_tb, sample_limit=n_samples)
        samples = np.asarray(sig.prbs_final(n_samples, sig_high, sig_low), dtype=np.float64)
        if arduino:
            samples = _quantize_arduino_pwm(samples)
        summary = (
            f"{label} · {sig.prbs_bits} bits · Tb={var_tb} · "
            f"{len(samples)} samples ({len(samples) * sample_period:g} s)"
        )
    elif kind == "sine":
        freq = float(cfg["frequency"])
        amp = float(cfg["amplitude"])
        bias = float(cfg["bias"])
        phase = float(cfg["phase"])
        if freq <= 0 or not np.isfinite(freq):
            raise ValueError("Frequency must be positive.")
        if amp < 0 or not np.isfinite(amp):
            raise ValueError("Amplitude must be non-negative.")
        if bias - amp < low - 1e-9 or bias + amp > high + 1e-9:
            raise ValueError(f"Sine wave values must stay within [{low:g}, {high:g}] {unit}.")
        t = np.arange(n_samples, dtype=np.float64) * sample_period
        samples = bias + amp * np.sin(2.0 * np.pi * freq * t + np.deg2rad(phase))
        samples = np.clip(samples, low, high)
        if arduino:
            samples = _quantize_arduino_pwm(samples)
        summary = f"{label} · {freq:g} Hz · {amp:g} {unit} amp · {bias:g} {unit} offset · {len(samples)} samples"
    elif kind == "square":
        freq = float(cfg["frequency"])
        duty = float(cfg["duty"])
        sig_low, sig_high = float(cfg["low"]), float(cfg["high"])
        if freq <= 0 or not np.isfinite(freq):
            raise ValueError("Frequency must be positive.")
        if not 0.0 <= duty <= 100.0:
            raise ValueError("Duty cycle must be between 0% and 100%.")
        if sig_low < low or sig_high > high or sig_low > sig_high:
            raise ValueError(f"Square / PWM levels must be within [{low:g}, {high:g}] {unit}.")
        if duty <= 0.0:
            samples = np.full(n_samples, sig_low, dtype=np.float64)
        elif duty >= 100.0:
            samples = np.full(n_samples, sig_high, dtype=np.float64)
        else:
            cycles = np.arange(n_samples, dtype=np.float64) * (freq * sample_period)
            # Allow for rounding in both products at the rising and falling edges.
            phase = (cycles + 2 * np.spacing(cycles)) % 1.0
            samples = np.where(phase < duty / 100.0, sig_high, sig_low)
        if arduino:
            samples = _quantize_arduino_pwm(samples)
        summary = f"{label} · {freq:g} Hz · {duty:g}% duty · {len(samples)} samples"
    else:
        raise ValueError(f"Unsupported signal source: {kind}")

    if arduino:
        mode_tag = "digital 0/5 V" if np.all((samples == 0.0) | (samples == 5.0)) else "PWM (0–255)"
        summary = f"{summary} · {mode_tag}"
    if kind in ("sine", "square") and freq >= 0.5 / sample_period:
        summary += (
            '<br><span style="color:#85390F; background-color:#FFF2E9">'
            f"Warning: Frequency at or above Nyquist ({0.5 / sample_period:g} Hz). "
            "Aliasing may occur.</span>"
        )
    return samples, summary


class _SimpleWaveformEditor(W.QDialog):
    """Parameter editor with live waveform preview for PRBS, Sine wave, and Square / PWM."""

    def __init__(
        self,
        kind,
        sample_period,
        duration,
        bounds,
        *,
        previous=None,
        arduino=False,
        parent=None,
        unit="V",
    ):
        super().__init__(parent)
        self.kind = kind
        self.sample_period = sample_period
        self.duration = duration
        self.bounds = bounds
        self.arduino = arduino
        self.unit = unit
        self.parameters = None
        self.samples = None
        self.fields = {}

        label = SIGNAL_SOURCE_LABELS[kind]
        self.setWindowTitle(label)
        form = W.QFormLayout(self)
        initial = previous or default_source_parameters(kind, sample_period, duration, bounds)
        for key, value in initial.items():
            editor = self._make_field(key, value)
            caption = _SIMPLE_FIELD_LABELS[key].replace("(V)", f"({unit})")
            editor.setAccessibleName(caption)
            form.addRow(caption, editor)
            self.fields[key] = editor

        self.apply = W.QPushButton("Apply")
        self.apply.clicked.connect(self.accept)
        style_dialog(self)
        editor_layout(self, f"Signal Generation / {label}", [self.apply], "", 820, 480)

        side = W.QWidget()
        plot_layout = W.QVBoxLayout(side)
        self.layout().removeWidget(self.context)
        self.context.setTextFormat(Qt.AutoText)
        self.context.setFixedWidth(320)
        plot_layout.addWidget(self.context, 1)
        self.preview = RealtimePlotWidget(parent=side)
        self.preview.setMinimumHeight(210)
        self.preview.add_panel("waveform", ylabel=f"Output ({unit})", xlabel="Time (s)")
        if arduino:
            self.preview.add_pwm_axis("waveform")
        self.preview.add_curve("waveform", "signal", label=label)
        plot_layout.addWidget(self.preview)
        self.layout().addWidget(side, 1, 1)

        for editor in self.fields.values():
            editor.valueChanged.connect(self.refresh)
        self.refresh()

    @staticmethod
    def _make_field(key, value):
        if key in ("bits", "var_tb", "seed"):
            field = W.QSpinBox(keyboardTracking=False)
            if key == "bits":
                field.setRange(3, 23)
            elif key == "var_tb":
                field.setRange(1, 100000)
            else:
                field.setRange(0, 2**31 - 1)
            field.setValue(int(value))
            return field
        field = W.QDoubleSpinBox(decimals=6, keyboardTracking=False)
        if key == "duty":
            field.setRange(0.0, 100.0)
            field.setDecimals(2)
        elif key == "phase":
            field.setRange(-360.0, 360.0)
            field.setDecimals(2)
        else:
            field.setRange(-1e6, 1e6)
        field.setValue(float(value))
        return field

    def refresh(self):
        self.parameters = self.samples = None
        curve = self.preview.curve("signal")
        params = {key: field.value() for key, field in self.fields.items()}
        try:
            samples, summary = generate_source_waveform(
                self.kind,
                self.sample_period,
                self.duration,
                self.bounds,
                params=params,
                arduino=self.arduino,
                unit=self.unit,
            )
        except (ValueError, TypeError, OverflowError) as error:
            curve.clear()
            self.context.setText(str(error))
        else:
            self.parameters, self.samples = params, samples
            positions = np.linspace(0, len(samples) - 1, min(len(samples), 2200), dtype=int)
            curve.setData(positions * self.sample_period, samples[positions])
            self.context.setText(
                f"{summary}<br>Output: {float(samples.min()):.4g} to {float(samples.max()):.4g} {self.unit}"
            )
        self.apply.setEnabled(self.samples is not None)

    def accept(self):
        self.refresh()
        if self.samples is not None:
            super().accept()


def open_source_editor(owner, sample_period, duration, bounds, *, arduino=False, parent=None):
    """Open the parameter configuration dialog for the currently selected built-in signal source."""
    kind = owner.signal_source_combo.currentData()
    if kind == "file":
        return False
    previous = owner.signal_source_settings.get(kind)
    unit = getattr(owner, "engineering_unit", "V") or "V"
    if kind in _EXCITATION_KINDS:
        dialog = _ExcitationEditor(
            kind,
            sample_period,
            duration,
            bounds,
            previous=previous,
            pwm="round" if arduino else None,
            parent=parent,
            unit=unit,
        )
    else:
        dialog = _SimpleWaveformEditor(
            kind,
            sample_period,
            duration,
            bounds,
            previous=previous,
            arduino=arduino,
            parent=parent,
            unit=unit,
        )
    if dialog.exec() and dialog.parameters is not None:
        owner.signal_source_settings[kind] = dialog.parameters
        return True
    return False
