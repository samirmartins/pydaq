import pytest

from pydaq.guis.excitation_editor import EXCITATION_LABELS, _ExcitationEditor
from pydaq.pydaq_global import PYDAQ_Global_GUI


@pytest.mark.parametrize("board", [0, 1])
def test_both_experiments_offer_the_same_excitation_menu(qtbot, board):
    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    desk.family.setCurrentIndex(board)
    desk.buttons.button(3).click()
    menu = desk.form.excitation_combo
    assert menu.currentData() == "prbs"
    assert [menu.itemText(i) for i in range(menu.count())] == list(EXCITATION_LABELS.values())
    desk.buttons.button(6).click()
    assert not hasattr(desk.form, "excitation_combo")


@pytest.mark.parametrize(
    "kind, fields",
    [
        ("aprbs", {"low", "high", "base", "min_hold", "max_hold", "seed"}),
        ("multisine", {"period", "frequencies", "amplitudes", "phases", "bias", "seed"}),
        ("chirp", {"start", "end", "sweep", "duration", "amplitude", "bias"}),
        ("band_limited_noise", {"low_frequency", "high_frequency", "rms", "bias", "seed"}),
        ("ternary", {"low", "middle", "high", "hold", "seed"}),
        (
            "double_pulse",
            {"base", "first_level", "second_level", "lead", "first", "gap", "second", "tail"},
        ),
    ],
)
def test_settings_show_only_fields_of_the_selected_signal(qtbot, kind, fields):
    editor = _ExcitationEditor(kind, 0.04, 10, (0, 5))
    qtbot.addWidget(editor)
    assert set(editor.fields) == fields
    assert editor.apply.isEnabled() and len(editor.waveform.values) <= 250


@pytest.mark.parametrize("board", [0, 1])
def test_live_preview_allows_one_repeating_block_with_warmup(qtbot, monkeypatch, board):
    from pydaq.guis.workbench import identification_split_problem

    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    desk.family.setCurrentIndex(board)
    desk.buttons.button(3).click()
    form = desk.form
    form.identification_mode.setCurrentIndex(form.identification_mode.findData("live"))
    form.Ts_in.setValue(0.04)
    form.sesh_dur_in.setValue(2.0)
    form.save_time_in.setValue(0.4)
    form.excitation_combo.setCurrentIndex(form.excitation_combo.findData("chirp"))
    form.excitation_settings["chirp"] = dict(
        start=1, end=4, sweep="linear", duration=2, amplitude=1, bias=2.5
    )

    def inspect(editor):
        assert editor.waveform is not None
        assert len(editor.waveform.values) == 50
        assert editor.preview.panel("excitation").getAxis("right").isVisible() == (board == 0)
        return 0

    monkeypatch.setattr(_ExcitationEditor, "exec", inspect)
    form.open_sig_config()
    assert not identification_split_problem(form)


def test_identification_keeps_separate_settings_and_discards_cancel(qtbot, monkeypatch):
    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    desk = window.workbench
    desk.buttons.button(3).click()
    form = desk.form
    form.Ts_in.setValue(0.04)
    form.sesh_dur_in.setValue(10)

    def apply(editor):
        editor.fields["seed"].setValue(17)
        editor.apply.click()
        return editor.result()

    menu = form.excitation_combo
    menu.setCurrentIndex(menu.findData("aprbs"))
    monkeypatch.setattr(_ExcitationEditor, "exec", apply)
    form.open_sig_config()
    assert form.excitation_settings["aprbs"]["seed"] == 17

    def cancel(editor):
        assert editor.fields["seed"].value() == 17
        editor.fields["seed"].setValue(88)
        editor.reject()
        return editor.result()

    menu.setCurrentIndex(menu.findData("chirp"))
    assert "chirp" not in form.excitation_settings
    menu.setCurrentIndex(menu.findData("aprbs"))
    monkeypatch.setattr(_ExcitationEditor, "exec", cancel)
    form.open_sig_config()
    assert form.excitation_settings["aprbs"]["seed"] == 17


@pytest.mark.parametrize("kind", ["multisine", "band_limited_noise"])
def test_frequency_preview_shows_the_selected_band_and_clears_invalid_settings(qtbot, kind):
    import numpy as np

    editor = _ExcitationEditor(kind, 0.04, 10, (0, 5))
    qtbot.addWidget(editor)
    curve = editor.preview.curve("spectrum")
    frequency, amplitude = curve.getData()
    if kind == "multisine":
        np.testing.assert_allclose(frequency[amplitude > 1e-9], editor.parameters["frequencies"])
        editor.fields["amplitudes"].setText("bad")
    else:
        nonzero = frequency[amplitude > 1e-9]
        assert np.min(nonzero) >= editor.parameters["low_frequency"]
        assert np.max(nonzero) <= editor.parameters["high_frequency"]
        editor.fields["rms"].setValue(-1)
    editor.refresh()
    assert curve.getData() == (None, None) and not editor.apply.isEnabled()
