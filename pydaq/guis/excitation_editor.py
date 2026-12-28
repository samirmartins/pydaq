"""Settings and waveform preview shared by the two experiment editors."""

import math

import numpy as np
from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

from ..utils.excitation import prepare_excitation
from .presentation import editor_layout, style_dialog
from .realtime_plot import RealtimePlotWidget

EXCITATION_LABELS = {
    "prbs": "PRBS",
    "aprbs": "APRBS",
    "multisine": "Multisine",
    "chirp": "Chirp",
    "band_limited_noise": "Band-limited noise",
    "ternary": "Ternary PRS",
    "double_pulse": "Double pulse",
}
FIELD_LABELS = {
    "low": "Low level (V)",
    "middle": "Middle level (V)",
    "high": "High level (V)",
    "base": "Baseline (V)",
    "bias": "Operating level (V)",
    "seed": "Seed",
    "min_hold": "Minimum hold (s)",
    "max_hold": "Maximum hold (s)",
    "hold": "Hold (s)",
    "period": "Period (s)",
    "frequencies": "Tone frequencies (Hz)",
    "amplitudes": "Tone amplitudes (V)",
    "phases": "Phases (degrees, blank for seeded phases)",
    "start": "Start frequency (Hz)",
    "end": "End frequency (Hz)",
    "sweep": "Sweep",
    "duration": "Sweep duration (s)",
    "amplitude": "Amplitude (V)",
    "low_frequency": "Lower cutoff (Hz)",
    "high_frequency": "Upper cutoff (Hz)",
    "rms": "AC RMS (V)",
    "first_level": "First pulse (V)",
    "second_level": "Second pulse (V)",
    "lead": "Lead time (s)",
    "first": "First pulse duration (s)",
    "gap": "Gap (s)",
    "second": "Second pulse duration (s)",
    "tail": "Recovery time (s)",
}


def install_excitation_menu(owner, combo):
    owner.excitation_combo = combo
    owner.excitation_settings = {}
    combo.setAccessibleName("Excitation")
    for kind, label in EXCITATION_LABELS.items():
        combo.addItem(label, kind)


def _defaults(kind, sample_period, duration, bounds):
    low, high = bounds
    base = (low + high) / 2
    amplitude = (high - low) / 5
    ticks = max(1, math.floor(duration / sample_period)) if sample_period > 0 else 1
    block = max(8, ticks // 3) * max(sample_period, 1e-6)
    hold = max(1, ticks // 20) * max(sample_period, 1e-6)
    return {
        "aprbs": dict(
            low=base - amplitude,
            high=base + amplitude,
            base=base,
            min_hold=hold,
            max_hold=2 * hold,
            seed=101,
        ),
        "multisine": dict(
            period=block,
            frequencies=[1 / block, 2 / block],
            amplitudes=[amplitude / 2, amplitude / 2],
            phases=None,
            bias=base,
            seed=101,
        ),
        "chirp": dict(
            start=1 / block,
            end=2 / block,
            sweep="linear",
            duration=block,
            amplitude=amplitude,
            bias=base,
        ),
        "band_limited_noise": dict(
            low_frequency=1 / block,
            high_frequency=2 / block,
            rms=amplitude / 4,
            bias=base,
            seed=101,
        ),
        "ternary": dict(
            low=base - amplitude, middle=base, high=base + amplitude, hold=hold, seed=101
        ),
        "double_pulse": dict(
            base=base,
            first_level=base + amplitude,
            second_level=base - amplitude,
            lead=hold,
            first=hold,
            gap=hold,
            second=hold,
            tail=hold,
        ),
    }[kind]


class _ExcitationEditor(W.QDialog):
    def __init__(
        self,
        kind,
        sample_period,
        duration,
        bounds,
        *,
        previous=None,
        prefix=0,
        suffix=0,
        pwm=None,
        parent=None,
        unit="V",
    ):
        super().__init__(parent)
        self.kind = kind
        self.sample_period = sample_period
        self.duration = duration
        self.bounds = bounds
        self.prefix = prefix
        self.suffix = suffix
        self.pwm = pwm
        self.unit = unit
        self.parameters = None
        self.waveform = None
        self.fields = {}
        self.setWindowTitle(EXCITATION_LABELS[kind])
        form = W.QFormLayout(self)
        for key, value in (previous or _defaults(kind, sample_period, duration, bounds)).items():
            editor = self._field(key, value)
            label = FIELD_LABELS[key].replace("(V)", f"({unit})")
            editor.setAccessibleName(label)
            form.addRow(label, editor)
            self.fields[key] = editor

        self.apply = W.QPushButton("Apply")
        self.apply.clicked.connect(self.accept)
        style_dialog(self)
        editor_layout(self, f"Excitation / {EXCITATION_LABELS[kind]}", [self.apply], "", 870, 560)
        side = W.QWidget()
        plot_layout = W.QVBoxLayout(side)
        self.layout().removeWidget(self.context)
        self.context.setFixedWidth(340)
        plot_layout.addWidget(self.context, 1)
        self.preview = RealtimePlotWidget(parent=side)
        self.preview.setMinimumHeight(210)
        self.preview.add_panel("excitation", ylabel=f"Output ({unit})", xlabel="Time (s)")
        if pwm is not None:
            self.preview.add_pwm_axis("excitation")
        self.preview.add_curve("excitation", "waveform", label=EXCITATION_LABELS[kind])
        self.spectrum = None
        if kind in ("multisine", "band_limited_noise"):
            self.preview.setMinimumHeight(320)
            self.preview.add_panel(
                "frequency", ylabel=f"Amplitude ({unit})", xlabel="Frequency (Hz)"
            )
            self.spectrum = self.preview.add_curve("frequency", "spectrum", label="AC spectrum")
        plot_layout.addWidget(self.preview)
        self.layout().addWidget(side, 1, 1)

        for editor in self.fields.values():
            if isinstance(editor, W.QLineEdit):
                editor.editingFinished.connect(self.refresh)
            elif isinstance(editor, W.QComboBox):
                editor.currentIndexChanged.connect(self.refresh)
            else:
                editor.valueChanged.connect(self.refresh)
        self.refresh()

    @staticmethod
    def _field(key, value):
        if key == "seed":
            field = W.QSpinBox(keyboardTracking=False)
            field.setRange(0, 2**31 - 1)
            field.setValue(value)
        elif key in ("frequencies", "amplitudes", "phases"):
            field = W.QLineEdit(", ".join(f"{item:.12g}" for item in value) if value else "")
        elif key == "sweep":
            field = W.QComboBox()
            field.addItems(["linear", "logarithmic"])
            field.setCurrentText(value)
        else:
            field = W.QDoubleSpinBox(decimals=9, keyboardTracking=False)
            field.setRange(-1e9, 1e9)
            field.setValue(value)
        return field

    def refresh(self):
        self.parameters = self.waveform = None
        curve = self.preview.curve("waveform")
        try:
            params = {}
            for key, field in self.fields.items():
                if isinstance(field, W.QLineEdit):
                    text = field.text().strip()
                    params[key] = [float(item) for item in text.split(",")] if text else None
                elif isinstance(field, W.QComboBox):
                    params[key] = field.currentText()
                else:
                    params[key] = field.value()
            wave = prepare_excitation(
                self.kind,
                self.sample_period,
                self.duration,
                params,
                self.bounds,
                prefix=self.prefix,
                suffix=self.suffix,
                pwm=self.pwm,
            )
        except (ValueError, TypeError, OverflowError) as error:
            curve.clear()
            if self.spectrum is not None:
                self.spectrum.clear()
            self.context.setText(str(error))
        else:
            self.parameters, self.waveform = params, wave
            values = wave.applied if wave.applied is not None else wave.values
            positions = np.linspace(0, len(values) - 1, min(len(values), 2200), dtype=int)
            curve.setData(positions * self.sample_period, values[positions])
            if self.spectrum is not None:
                count = wave.block_samples or len(values) - self.prefix - self.suffix
                segment = values[self.prefix : self.prefix + count]
                frequencies = np.fft.rfftfreq(count, self.sample_period)
                amplitudes = 2 * np.abs(np.fft.rfft(segment - segment.mean())) / count
                if count % 2 == 0:
                    amplitudes[-1] /= 2
                self.spectrum.setData(frequencies[1:], amplitudes[1:])
            ac = values - values.mean()
            rms = np.sqrt(np.mean(ac**2))
            crest = np.max(np.abs(ac)) / rms if rms else 0
            text = (
                f"{len(values)} samples · {len(values) * self.sample_period:g} s\n"
                f"Output: {min(values):.6g} to {max(values):.6g} {self.unit}\n"
                f"AC RMS: {rms:.6g} {self.unit} · Crest factor: {crest:.4g}"
            )
            if wave.block_samples:
                text += f"\nBlock: {wave.block_samples * self.sample_period:g} s"
            for name, value in wave.effective.items():
                label = FIELD_LABELS[name].replace("(V)", f"({self.unit})")
                text += f"\n{label}: {value:.9g}"
            self.context.setText(text)
        self.apply.setEnabled(self.waveform is not None)

    def accept(self):
        self.refresh()
        if self.waveform is not None:
            super().accept()


def open_excitation_editor(owner, period, duration, bounds, **options):
    kind = owner.excitation_combo.currentData()
    options.setdefault("unit", getattr(owner, "engineering_unit", "V") or "V")
    dialog = _ExcitationEditor(
        kind, period, duration, bounds, previous=owner.excitation_settings.get(kind), **options
    )
    if dialog.exec() and dialog.parameters is not None:
        owner.excitation_settings[kind] = dialog.parameters


def install_ddc_excitation_menu(dialog, *, arduino):
    """Let the cycle review and edit the waveform received from the Workbench."""
    combo = W.QComboBox()
    install_excitation_menu(dialog, combo)
    dialog.configure_excitation = W.QPushButton("Configure signal")
    form = dialog.group_prbs.layout()
    form.insertRow(0, "Excitation", combo)
    form.insertRow(1, dialog.configure_excitation)

    prbs_dialog = W.QDialog(dialog)
    prbs_dialog.setWindowTitle("Configure PRBS")
    prbs_layout = W.QVBoxLayout(prbs_dialog)
    prbs_layout.addWidget(dialog.auto_prbs)
    auto_note = W.QLabel(
        "PYDAQ will run a brief step test when you start collection and configure Bits and Tb_var automatically.",
        wordWrap=True,
    )
    auto_note.setVisible(dialog.auto_prbs.isChecked())
    dialog.auto_prbs.toggled.connect(auto_note.setVisible)
    prbs_layout.addWidget(auto_note)
    prbs_form = W.QFormLayout()
    fields = (
        dialog.spin_prbs_bits,
        dialog.spin_prbs_seed,
        dialog.spin_var_tb,
        dialog.spin_vmin,
        dialog.spin_vmax,
    )
    for field in fields:
        row = form.takeRow(field)
        label = row.labelItem.widget() if row.labelItem is not None else None
        if label is not None:
            prbs_form.addRow(label, field)
        else:
            prbs_form.addRow(field)
    if hasattr(dialog, "label_prbs_pwm"):
        form.takeRow(dialog.label_prbs_pwm)
        prbs_form.addRow(dialog.label_prbs_pwm)
    prbs_layout.addLayout(prbs_form)
    done = W.QPushButton("Close")
    done.clicked.connect(prbs_dialog.accept)
    prbs_layout.addWidget(done, alignment=C.Qt.AlignRight)
    style_dialog(prbs_dialog)
    prbs_dialog.setMinimumWidth(420)
    dialog.prbs_dialog = prbs_dialog

    def refresh():
        prbs = combo.currentData() == "prbs"
        dialog.group_prbs.setTitle("Excitation")
        index = dialog.tabs.indexOf(dialog.tab_prbs)
        dialog.tabs.setTabText(index, "01 Excitation collection")
        dialog.configure_excitation.setVisible(True)
        if dialog.prbs_summary is not None:
            dialog.prbs_summary.setVisible(prbs)
        if arduino:
            dialog._update_prbs_pwm()

    def configure():
        if dialog.thread is not None:
            return
        if combo.currentData() == "prbs":
            prbs_dialog.exec()
            return
        simulated = (dialog._incoming if arduino else dialog.cfg0).get("simulate", False)
        open_excitation_editor(
            dialog,
            dialog.spin_ts.value(),
            dialog.spin_collection_time.value(),
            (dialog.spin_umin.value(), dialog.spin_umax.value()),
            pwm="round" if arduino and not simulated else None,
            parent=dialog,
        )

    combo.currentIndexChanged.connect(refresh)
    dialog.configure_excitation.clicked.connect(configure)
    refresh()


def copy_excitation_settings(source, target):
    """Transfer accepted settings between the Workbench and its cycle window."""
    if not hasattr(source, "excitation_combo") or not hasattr(target, "excitation_combo"):
        return
    target.excitation_settings = {
        kind: values.copy() for kind, values in source.excitation_settings.items()
    }
    target.excitation_combo.setCurrentIndex(
        target.excitation_combo.findData(source.excitation_combo.currentData())
    )


def configure_ddc_excitation(dialog, config, *, arduino):
    kind = dialog.excitation_combo.currentData()
    if kind == "prbs":
        from .prbs_designer import configure_ddc_prbs

        return configure_ddc_prbs(dialog, config)
    if kind not in dialog.excitation_settings:
        raise ValueError("Configure the selected excitation before starting.")
    params = dialog.excitation_settings[kind].copy()
    wave = prepare_excitation(
        kind,
        config["Ts"],
        dialog.spin_collection_time.value(),
        params,
        (dialog.spin_umin.value(), dialog.spin_umax.value()),
        pwm="round" if arduino and not config["simulate"] else None,
    )
    config.update(
        excitation_kind=kind,
        excitation_parameters=params,
        excitation_waveform=wave,
        cycles=len(wave.values),
    )
    if arduino:
        config["collection_time"] = len(wave.values) * config["Ts"]
    return config
