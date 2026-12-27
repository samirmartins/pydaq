import numpy as np
import pytest
from PySide6 import QtWidgets

from pydaq.guis import signal_generation_sources as sgs


@pytest.mark.parametrize(
    "kind",
    [
        "prbs",
        "aprbs",
        "multisine",
        "chirp",
        "band_limited_noise",
        "ternary",
        "double_pulse",
        "sine",
        "square",
    ],
)
@pytest.mark.parametrize("arduino", [True, False], ids=["arduino", "nidaq"])
def test_builtin_waveforms_generate_valid_samples_within_bounds(kind, arduino):
    bounds = (0.0, 5.0) if arduino else (-5.0, 5.0)
    samples, summary = sgs.generate_source_waveform(kind, 0.05, 10.0, bounds, arduino=arduino)
    assert samples.ndim == 1 and len(samples) >= 2
    assert np.all(np.isfinite(samples))
    assert float(samples.min()) >= bounds[0] - 1e-6
    assert float(samples.max()) <= bounds[1] + 1e-6
    assert sgs.SIGNAL_SOURCE_LABELS[kind] in summary


@pytest.mark.parametrize("kind", ["prbs", "sine", "square"])
@pytest.mark.parametrize("duration, expected", [(0.3, 3), (0.29, 2)])
def test_generated_signal_counts_complete_periods(kind, duration, expected):
    samples, _ = sgs.generate_source_waveform(kind, 0.1, duration, (0.0, 5.0))
    assert len(samples) == expected


@pytest.mark.parametrize("frequency, duty", [(50, 50), (50, 25), (70, 30)])
def test_square_edges_follow_sample_indices(frequency, duty):
    samples, _ = sgs.generate_source_waveform(
        "square",
        0.001,
        10.0,
        (0.0, 5.0),
        {"frequency": frequency, "duty": duty},
    )
    # Integer arithmetic gives the exact phase in thousandths of a cycle at 1 kHz.
    phase = (np.arange(10_000) * frequency) % 1000
    np.testing.assert_array_equal(samples, np.where(phase < duty * 10, 5.0, 0.0))


def test_sine_and_square_respect_parameters_and_validate_bounds():
    sine, summary = sgs.generate_source_waveform(
        "sine",
        0.01,
        2.0,
        (0.0, 5.0),
        params={"frequency": 1.0, "amplitude": 2.0, "bias": 2.5, "phase": 0.0},
        arduino=True,
    )
    assert len(sine) == 200
    assert 0.4 <= float(sine.min()) <= 0.6
    assert 4.4 <= float(sine.max()) <= 4.6
    assert "1 Hz" in summary

    square, sq_summary = sgs.generate_source_waveform(
        "square",
        0.01,
        1.0,
        (0.0, 5.0),
        params={"frequency": 2.0, "duty": 25.0, "low": 0.0, "high": 5.0},
        arduino=True,
    )
    assert len(square) == 100
    assert set(square.tolist()) == {0.0, 5.0}
    assert np.isclose(np.mean(square == 5.0), 0.25, atol=0.05)
    assert "25%" in sq_summary

    with pytest.raises(ValueError, match="within"):
        sgs.generate_source_waveform(
            "sine",
            0.01,
            1.0,
            (0.0, 5.0),
            params={"frequency": 1.0, "amplitude": 4.0, "bias": 2.5, "phase": 0.0},
            arduino=True,
        )

    with pytest.raises(ValueError, match="Duty cycle"):
        sgs.generate_source_waveform(
            "square",
            0.01,
            1.0,
            (0.0, 5.0),
            params={"frequency": 1.0, "duty": 120.0, "low": 0.0, "high": 5.0},
            arduino=True,
        )


@pytest.mark.parametrize("kind", ["sine", "square"])
def test_nyquist_warning_does_not_block_or_change_the_signal(qtbot, kind):
    editor = sgs._SimpleWaveformEditor(kind, 0.01, 1.0, (0.0, 5.0))
    qtbot.addWidget(editor)
    for frequency in (50, 90, 40):
        editor.fields["frequency"].setValue(frequency)
        assert ("Nyquist (50 Hz)" in editor.context.text()) == (frequency >= 50)
        assert editor.apply.isEnabled()
        cycles = np.arange(100) * frequency
        if kind == "square":
            expected = np.where(cycles % 100 < 50, 5.0, 0.0)
        else:
            expected = 2.5 + 2.0 * np.sin(2 * np.pi * cycles / 100)
        np.testing.assert_allclose(editor.samples, expected, atol=1e-12)


@pytest.mark.parametrize("route", [1, 2], ids=["signal-generation", "open-loop"])
def test_nyquist_warning_follows_sample_period(qtbot, arduino, nidaq, clock, route):
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    desk.buttons.button(route).click()
    form = desk.form
    form.signal_source_settings["sine"] = {"frequency": 90}
    form.signal_source_combo.setCurrentIndex(form.signal_source_combo.findData("sine"))
    form.Ts_in.setValue(0.01)
    assert "Nyquist (50 Hz)" in form.signal_summary_label.text()
    assert desk.actions.isEnabled()
    form.Ts_in.setValue(0.005)
    assert "Nyquist" not in form.signal_summary_label.text()


def test_simple_waveform_editor_updates_parameters_on_accept(qtbot, monkeypatch):
    class DummyOwner:
        def __init__(self):
            self.signal_source_combo = QtWidgets.QComboBox()
            sgs.install_signal_source_menu(self, self.signal_source_combo)
            self.signal_source_settings = {}

    owner = DummyOwner()
    qtbot.addWidget(owner.signal_source_combo)
    owner.signal_source_combo.setCurrentIndex(owner.signal_source_combo.findData("sine"))

    def fake_exec(dialog):
        dialog.fields["frequency"].setValue(2.5)
        dialog.refresh()
        return QtWidgets.QDialog.Accepted

    monkeypatch.setattr(sgs._SimpleWaveformEditor, "exec", fake_exec)
    changed = sgs.open_source_editor(owner, 0.05, 10.0, (0.0, 5.0), arduino=True)
    assert changed is True
    assert owner.signal_source_settings["sine"]["frequency"] == pytest.approx(2.5)


def test_workbench_signal_generation_switches_between_file_and_builtin_sources(
    qtbot, arduino, nidaq, clock, tmp_path
):
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    app_win = PYDAQ_Global_GUI()
    qtbot.addWidget(app_win)
    desk = app_win.workbench
    desk.family.setCurrentIndex(0)  # Arduino
    desk.buttons.button(1).click()  # Signal Generation
    form = desk.form
    preview = desk.forms.currentWidget().findChild(QtWidgets.QLabel, "signalPreview")

    # Default is Data file
    assert form.signal_source_combo.currentData() == "file"
    assert not form.signal_duration_in.isVisibleTo(desk.forms.currentWidget())
    assert not form.signal_config_button.isVisibleTo(desk.forms.currentWidget())

    # Switch to Sine wave
    form.signal_source_combo.setCurrentIndex(form.signal_source_combo.findData("sine"))
    assert form.signal_duration_in.isVisibleTo(desk.forms.currentWidget())
    assert form.signal_config_button.isVisibleTo(desk.forms.currentWidget())
    assert not form.path_line_edit.isVisibleTo(desk.forms.currentWidget())
    assert "Sine wave" in preview.accessibleName()
    assert "PWM (0–255)" in preview.accessibleName()
    assert desk.actions.isEnabled()

    # Run Arduino Signal Generation with the built-in Sine wave
    form.no_plot_radio.setChecked(True)
    form.Ts_in.setValue(0.1)
    form.signal_duration_in.setValue(0.5)
    emitted = []
    form.signals.returned.connect(emitted.append)
    form.start_func_signal_generation()
    assert len(emitted) == 1
    sent_obj = emitted[0]
    assert sent_obj.data.shape[0] == 5
    assert any(
        ":" in cmd and not cmd.endswith(":0") and not cmd.endswith(":255") for cmd in arduino.sent
    )

    # Switch to NI-DAQ and run built-in Chirp
    desk.family.setCurrentIndex(1)
    desk.buttons.button(1).click()
    form_ni = desk.form
    form_ni.signal_source_combo.setCurrentIndex(form_ni.signal_source_combo.findData("chirp"))
    form_ni.no_plot_radio.setChecked(True)
    form_ni.Ts_in.setValue(0.1)
    form_ni.signal_duration_in.setValue(1.0)
    emitted_ni = []
    form_ni.signals.returned.connect(emitted_ni.append)
    form_ni.start_func_signal_generation()
    assert len(emitted_ni) == 1
    assert emitted_ni[0].data.shape[0] >= 5
