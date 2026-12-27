import fakes
import numpy as np
import pytest
from fakes import constant
from scipy.signal import butter, cheby1, cheby2, ellip, firwin, lfilter

from pydaq.data_acquisition import DataAcquisition
from pydaq.guis import digital_filters_nidaq_widget
from pydaq.guis.data_acquisition_arduino_widget import DataAcquisition_Arduino_Widget
from pydaq.guis.data_acquisition_nidaq_widget import DataAcquisition_NIDAQ_Widget

TS = 0.1
FS = 1 / TS
NYQUIST = FS / 2
TABS = {"arduino": DataAcquisition_Arduino_Widget, "nidaq": DataAcquisition_NIDAQ_Widget}
FILTER_WINDOWS = [
    digital_filters_nidaq_widget.Digital_Filters_NIDAQ_Widget,
]


@pytest.fixture
def tab(qtbot, arduino, nidaq, clock, tmp_path):
    def make(board, save_filter=True, **choices):
        arduino.plant = nidaq.plant = constant(ch0=2.5)
        widget = TABS[board]()
        qtbot.addWidget(widget)
        widget.path_line_edit.setText(str(tmp_path))
        widget.Ts_in.setValue(TS)
        widget.sesh_dur_in.setValue(2)
        widget.yes_radio.click()  # opens the filter window
        window = widget.filterWindow
        window.no_fr.setChecked(True)
        for name, value in choices.items():
            box = getattr(window, name)
            if isinstance(value, bool):
                box.setChecked(value)
            elif hasattr(box, "setCurrentText"):
                box.setCurrentText(value)
            else:
                box.setText(value)
        if save_filter:
            window.save_button.click()
        widget.received = []
        widget.signals.returned.connect(widget.received.append)
        return widget

    return make


def start(widget):
    widget.start_data_acquisition.released.emit()


def expected_taps(kind, window="hamming"):
    if kind in ("bandpass", "bandstop"):
        return firwin(11, [2 / NYQUIST, 4 / NYQUIST], window=window, pass_zero=kind)
    return firwin(11, 3 / NYQUIST, window=window, pass_zero=kind)


# Cutoffs below 5 Hz, the Nyquist frequency of the acquisition, so they stay valid once B35 is fixed.
FIR = dict(order_fir="10", cutoff_fir="3", fc1_line="2", fc2_line="4")


@pytest.mark.parametrize("kind", ["lowpass", "highpass", "bandpass", "bandstop"])
@pytest.mark.parametrize("board", TABS)
def test_fir(tab, load, errors, board, kind):
    widget = tab(board, type_box=kind, **FIR)
    start(widget)
    data = widget.received[0]
    ch = data.channels[0]
    np.testing.assert_allclose(
        data.data_filtered[ch], lfilter(expected_taps(kind), 1, data.data[ch])
    )
    np.testing.assert_allclose(load("filter_coeffs.dat"), expected_taps(kind), atol=1e-6)


@pytest.mark.parametrize("window", ["Hann", "Bartlett-Hann", "Blackman"])
def test_fir_windows(tab, load, window):
    start(tab("arduino", design_box=window, **FIR))
    name = {"Hann": "hann", "Bartlett-Hann": "barthann", "Blackman": "blackman"}[window]
    np.testing.assert_allclose(load("filter_coeffs.dat"), expected_taps("lowpass", name), atol=1e-6)


@pytest.mark.parametrize("window", ["Gauss", "Kaiser"])
@pytest.mark.parametrize("board", TABS)
def test_fir_parametric_windows(tab, qtbot, board, window):
    widget = tab(board, design_box=window, **FIR)
    with qtbot.capture_exceptions() as raised:
        start(widget)
    assert not raised and widget.received


DESIGNS = {
    "Butterworth": lambda w, kind: butter(2, w, btype=kind),
    "Chebyshev Type I": lambda w, kind: cheby1(2, 2, w, btype=kind),
    "Chebyshev Type II": lambda w, kind: cheby2(2, 30, w, btype=kind),
    "Elliptic": lambda w, kind: ellip(2, 2, 30, w, btype=kind),
}


@pytest.mark.parametrize("design", DESIGNS)
@pytest.mark.parametrize("board", TABS)
def test_iir(tab, board, design):
    widget = tab(
        board,
        type_filter="IIR",
        designbox_iir=design,
        typebox_iir="lowpass",
        order_iir="2",
        cutoff_iir="3",
        rp="2",
        rs="30",
    )
    start(widget)
    data = widget.received[0]
    ch = data.channels[0]
    b, a = DESIGNS[design](3 / NYQUIST, "lowpass")
    np.testing.assert_allclose(data.data_filtered[ch], lfilter(b, a, data.data[ch]))


@pytest.mark.parametrize("kind", ["FIR", "IIR"])
@pytest.mark.parametrize("board", TABS)
def test_frequency_response(tab, qtbot, board, kind):
    from pydaq.guis.realtime_plot import get_open_plot_windows

    widget = tab(board, type_filter=kind, yes_fr=True, order_iir="2", cutoff_iir="3", **FIR)
    with qtbot.capture_exceptions() as raised:
        start(widget)
    assert not raised and get_open_plot_windows()


def spectra(tab, board, kind):
    """Run a filtered acquisition with the frequency response; return data and plot windows."""
    from pydaq.guis.realtime_plot import get_open_plot_windows

    widget = tab(board, type_filter=kind, yes_fr=True, order_iir="2", cutoff_iir="3", **FIR)
    start(widget)
    data = widget.received[0]
    ch = data.channels[0]
    return data.data[ch], data.data_filtered[ch], list(get_open_plot_windows())


@pytest.mark.parametrize("kind", ["FIR", "IIR"])
@pytest.mark.parametrize("board", TABS)
def test_spectrum_magnitudes(tab, board, kind):
    raw, filtered, windows = spectra(tab, board, kind)
    assert len(windows) == 1
    panels = (windows[0].plot_widget.panel("orig"), windows[0].plot_widget.panel("filt"))
    for panel, signal in zip(panels, (raw, filtered)):
        magnitude = np.abs(np.fft.fft(signal))[: len(signal) // 2]
        if kind == "FIR":  # the FIR plot is normalised, the IIR one is not
            magnitude = magnitude / magnitude.max() * 100
        _, y_data = panel.listDataItems()[0].getData()
        np.testing.assert_allclose(y_data, magnitude, rtol=1e-4, atol=1e-4)


@pytest.mark.parametrize("kind", ["FIR", "IIR"])
@pytest.mark.parametrize("board", TABS)
def test_spectrum_frequencies(tab, board, kind):
    raw, _, windows = spectra(tab, board, kind)
    frequencies = np.fft.fftfreq(len(raw), TS)[: len(raw) // 2]
    x_data, _ = windows[0].plot_widget.panel("orig").listDataItems()[0].getData()
    np.testing.assert_allclose(x_data, frequencies, rtol=1e-4)


def test_iir_spectrum_names_the_channel(tab):
    _, _, windows = spectra(tab, "nidaq", "IIR")
    assert any(key.startswith("orig:") and "ai0" in key for key in windows[0].plot_widget._curves)


@pytest.mark.parametrize("board", TABS)
def test_cutoff_is_in_hertz(tab, load, board):
    start(tab(board, order_fir="11", cutoff_fir="1"))
    np.testing.assert_allclose(load("filter_coeffs.dat"), firwin(12, 1, fs=1 / TS), atol=1e-6)


@pytest.mark.parametrize(
    "fields",
    [
        dict(cutoff_fir="8"),
        dict(type_box="bandpass", fc1_line="4", fc2_line="2"),
        dict(type_filter="IIR", cutoff_iir="8"),
        dict(type_filter="IIR", typebox_iir="bandpass", fc1_line_iir="4", fc2_line_iir="2"),
    ],
    ids=["fir", "fir-swapped", "iir", "iir-swapped"],
)
@pytest.mark.parametrize("board", TABS)
def test_invalid_cutoff_is_reported(tab, qtbot, errors, board, fields):
    """Cutoffs must be increasing and below 0.5 / Ts; otherwise nothing is acquired (B35, B72)."""
    widget = tab(board, **fields)
    with qtbot.capture_exceptions() as raised:
        start(widget)
    assert not raised and not widget.received and "below 5 Hz" in errors[0]


@pytest.mark.parametrize("board", TABS)
def test_fractional_ripple(tab, qtbot, board):
    with qtbot.capture_exceptions() as raised:
        widget = tab(
            board,
            type_filter="IIR",
            designbox_iir="Chebyshev Type I",
            order_iir="2",
            cutoff_iir="3",
            rp="0.5",
        )
        start(widget)
    assert not raised and widget.received


@pytest.mark.parametrize("board", TABS)
def test_filter_window_closed_without_saving(tab, qtbot, board):
    widget = tab(board, save_filter=False)
    widget.filterWindow.close()
    with qtbot.capture_exceptions() as raised:
        start(widget)
    assert not raised


@pytest.mark.parametrize("cls", FILTER_WINDOWS, ids=["used"])
def test_filter_window_fields_follow_the_type(qtbot, cls):
    window = cls()
    qtbot.addWidget(window)
    window.show()
    window.type_filter.setCurrentText("IIR")
    assert window.iir_widget.isVisibleTo(window) and not window.fir_widget.isVisibleTo(window)
    window.type_filter.setCurrentText("FIR")
    assert window.fir_widget.isVisibleTo(window)
    for kind, two_cutoffs in (("bandpass", True), ("lowpass", False), ("bandstop", True)):
        window.type_box.setCurrentText(kind)
        assert window.fc_widget.isVisibleTo(window.fc_widget.parentWidget()) is two_cutoffs
    received = []
    window.dataEntered.connect(received.append)
    window.save_button.click()
    assert received[0]["type"] == "bandstop" and received[0]["filter"] == "FIR"


@pytest.mark.parametrize(
    "design, disabled",
    [
        ("Chebyshev Type I", ["rs"]),
        ("Chebyshev Type II", ["rp"]),
        ("Elliptic", []),
        ("Butterworth", ["rp", "rs"]),
    ],
)
def test_unused_ripple_is_disabled(qtbot, design, disabled):
    window = digital_filters_nidaq_widget.Digital_Filters_NIDAQ_Widget()
    qtbot.addWidget(window)
    window.designbox_iir.setCurrentText("Elliptic")
    window.designbox_iir.setCurrentText(design)
    assert [n for n in ("rp", "rs") if not getattr(window, n).isEnabled()] == disabled
    for kind, two in (("bandpass", True), ("highpass", False)):
        window.typebox_iir.setCurrentText(kind)
        assert window.fc_widget_2.isVisibleTo(window.fc_widget_2.parentWidget()) is two


@pytest.mark.parametrize("kind", ["bandpass", "bandstop"])
@pytest.mark.parametrize("board", TABS)
def test_iir_bandpass_and_bandstop_use_two_cutoffs(tab, qtbot, board, kind):
    """IIR bandpass/bandstop must emit Fc1_iir/Fc2_iir and pass [Wn1, Wn2] (B71)."""
    widget = tab(
        board,
        type_filter="IIR",
        designbox_iir="Butterworth",
        typebox_iir=kind,
        order_iir="2",
        fc1_line_iir="1",
        fc2_line_iir="3",
    )
    with qtbot.capture_exceptions() as raised:
        start(widget)
    assert not raised and widget.received
    b, a = butter(2, [1 / NYQUIST, 3 / NYQUIST], btype=kind)
    data = widget.received[0]
    ch = data.channels[0]
    np.testing.assert_allclose(data.data_filtered[ch], lfilter(b, a, data.data[ch]))


@pytest.mark.parametrize("kind", ["highpass", "bandstop"])
def test_fir_nyquist_passband_requires_even_order(qtbot, kind):
    editor = digital_filters_nidaq_widget.Digital_Filters_NIDAQ_Widget()
    qtbot.addWidget(editor)
    editor.enable_preview(TS)
    editor.fc1_line.setText("2")
    editor.fc2_line.setText("4")
    editor.type_box.setCurrentText(kind)
    editor.order_fir.setText("51")
    assert "even order" in editor.context.text()
    assert editor.response.curve("gain").getData()[0] is None
    assert not editor.save_button.isEnabled()
    editor.order_fir.setText("50")
    assert "51 taps" in editor.context.text()
    assert editor.save_button.isEnabled()


@pytest.mark.parametrize("kind", ["FIR", "IIR"])
@pytest.mark.parametrize("board", TABS)
def test_frequency_response_works_when_save_is_no(tab, qtbot, monkeypatch, errors, board, kind):
    """plot_frequency_response must not read .dat files from disk when Save=No (B73)."""
    from pydaq.guis.realtime_plot import close_all_plot_windows, get_open_plot_windows

    extra = (
        dict(type_filter="FIR", order_fir="11", cutoff_fir="3")
        if kind == "FIR"
        else dict(type_filter="IIR", designbox_iir="Butterworth", order_iir="2", cutoff_iir="3")
    )
    widget = tab(board, yes_fr=True, **extra)
    widget.no_save_radio.setChecked(True)
    with qtbot.capture_exceptions() as raised:
        start(widget)
    assert not raised and get_open_plot_windows() and not errors
    close_all_plot_windows()

    # The same acquisition with a failing board: nothing is plotted or returned.
    def fail(*args):
        raise OSError("device unplugged")

    firmware = iter([True, False])  # detected by the tab, lost when the acquisition starts
    monkeypatch.setattr(DataAcquisition, "_verify_arduino_firmware", lambda self: next(firmware))
    monkeypatch.setattr(fakes.FakeTask, "read", fail)
    widget.received.clear()
    with qtbot.capture_exceptions() as raised, pytest.warns(UserWarning):
        start(widget)
    assert not raised and not get_open_plot_windows() and not widget.received
    assert "Acquisition failed" in errors[0]


def test_iir_frequency_response_guards_short_data(tab, monkeypatch, tmp_path):
    """plot_frequency_response must not crash with IndexError for IIR when x.size < 2 (B73)."""
    from pydaq.guis.gui_helpers import plot_frequency_response

    widget = tab(
        "arduino",
        yes_fr=True,
        type_filter="IIR",
        designbox_iir="Butterworth",
        order_iir="2",
        cutoff_iir="3",
    )
    widget.b, widget.a = butter(2, 3 / NYQUIST, btype="lowpass")
    np.savetxt(tmp_path / "time.dat", [0.0])
    np.savetxt(tmp_path / "data.dat", [1.0])
    np.savetxt(tmp_path / "data_filtered.dat", [1.0])
    plot_frequency_response(widget)


@pytest.mark.parametrize("kind", ["FIR", "IIR"])
def test_frequency_response_is_one_window_for_all_channels(qtbot, monkeypatch, kind):
    from types import SimpleNamespace

    from PySide6 import QtWidgets
    from scipy.signal import firwin, freqz

    from pydaq.guis import gui_helpers, realtime_plot

    monkeypatch.setattr(realtime_plot.RealtimePlotWindow, "show_blocking", lambda self: None)
    t = np.arange(200) * 0.01
    widget = SimpleNamespace(fr=True, filter=kind, get_selected_channels=lambda: ["A0", "A1"])
    if kind == "FIR":
        widget.fir_coeff = firwin(11, 10, fs=100)
        coeffs = (widget.fir_coeff, 1.0)
    else:
        widget.b, widget.a = coeffs = butter(2, 10, fs=100)
    result = SimpleNamespace(
        channels=["A0", "A1"],
        time_var={"A0": t.tolist(), "A1": t.tolist()},
        data={"A0": np.sin(2 * np.pi * 5 * t), "A1": np.zeros_like(t)},
        data_filtered={"A0": np.sin(2 * np.pi * 5 * t), "A1": np.zeros_like(t)},
    )
    win = gui_helpers.plot_frequency_response(widget, data_acquisition_obj=result)
    qtbot.addWidget(win)
    assert win.plot_widget.panel("phase").getAxis("bottom").autoSIPrefixScale == 1
    curves = win.plot_widget._curves
    assert {"orig:A0", "orig:A1", "filt:A0", "filt:A1", "filter"} <= set(curves)
    assert all(
        np.all(np.isfinite(c.getData()[1])) for c in curves.values()
    )  # constant A1 has no NaN
    f, gain = curves["filter"].getOriginalDataset()
    np.testing.assert_allclose(gain, abs(freqz(*coeffs, worN=f, fs=100)[1]), atol=1e-12)
    phase_f, phase = curves["phase"].getOriginalDataset()
    valid = np.isfinite(phase)
    expected = freqz(*coeffs, worN=len(f), fs=100)[1]
    np.testing.assert_allclose(phase_f[valid], f[abs(expected) > 1e-12])
    np.testing.assert_allclose(
        phase[valid], np.angle(expected[abs(expected) > 1e-12], deg=True), atol=1e-8
    )
    linear = curves["orig:A0"].getData()[1].copy()
    {a.text(): a for a in win.findChild(QtWidgets.QToolBar).actions()}["dB"].trigger()
    db = curves["orig:A0"].getData()[1]
    assert db.max() == pytest.approx(20 * np.log10(linear.max())) and np.all(np.isfinite(db))
    assert curves["phase"].getOriginalDataset()[1] is phase


@pytest.mark.parametrize("source", ["arduino", "nidaq"])
def test_frequency_analysis_stops_on_invalid_clock(source, errors):
    from types import SimpleNamespace

    from pydaq.guis.gui_helpers import plot_frequency_response

    widget = SimpleNamespace(fr=True, filter="FIR")
    result = SimpleNamespace(channels=["A0"], time_var={"A0": [0.0, 0.01]})
    if source == "arduino":
        result.timing = SimpleNamespace(valid=False)
    else:
        result.ni_timing = SimpleNamespace(error=None, dropped=1)
    assert plot_frequency_response(widget, data_acquisition_obj=result) is None
    assert "Irregular sampling" in errors[-1]


def test_disk_frequency_response_rejects_gaps_and_labels_a_single_channel(
    tmp_path, qtbot, monkeypatch, errors
):
    from types import SimpleNamespace

    from pydaq.guis import gui_helpers

    monkeypatch.setattr(gui_helpers.RealtimePlotWindow, "show_blocking", lambda self: None)
    widget = SimpleNamespace(
        fr=True,
        filter="IIR",
        b=[1.0],
        a=[1.0],
        channels=["ai2"],
        path_line_edit=SimpleNamespace(text=lambda: str(tmp_path)),
    )
    for filename in ("data.dat", "data_filtered.dat"):
        np.savetxt(tmp_path / filename, [0.0, 1.0, 0.0, -1.0])
    np.savetxt(tmp_path / "time.dat", [0.0, 0.1, 0.4, 0.5])
    assert gui_helpers.plot_frequency_response(widget, False) is None
    assert "Irregular sampling" in errors[-1]
    np.savetxt(tmp_path / "time.dat", [0.0, 0.1, 0.2, 0.3])
    win = gui_helpers.plot_frequency_response(widget, False)
    qtbot.addWidget(win)
    for prefix in ("orig", "filt"):
        f, magnitude = win.plot_widget.curve(f"{prefix}:ai2").getOriginalDataset()
        np.testing.assert_allclose(f, [0.0, 2.5])
        np.testing.assert_allclose(magnitude, [0.0, 2.0])


@pytest.mark.parametrize(
    "kind,order,message",
    [
        ("FIR", 0, "positive FIR"),
        ("FIR", 8193, "preview"),
        ("IIR", 33, "preview"),
    ],
)
def test_filter_preview_rejects_out_of_range_orders(kind, order, message):
    from types import SimpleNamespace

    from pydaq.guis.gui_helpers import design_filter

    config = SimpleNamespace(
        filter=kind, type="lowpass", type_irr="lowpass", orderfir=order, orderiir=order
    )
    with pytest.raises(ValueError, match=message):
        design_filter(config, 100.0, preview=True)
