import matplotlib.pyplot as plt
import numpy as np
import pytest
from scipy.signal import butter, cheby1, cheby2, ellip, firwin, lfilter

import fakes
from fakes import constant
from pydaq.get_data import GetData
from pydaq.guis import digital_filters_nidaq_widget
from pydaq.guis.getdata_arduino_widget import GetData_Arduino_Widget
from pydaq.guis.getdata_nidaq_widget import GetData_NIDAQ_Widget

TS = 0.1
FS = 1 / TS
NYQUIST = FS / 2
TABS = {"arduino": GetData_Arduino_Widget, "nidaq": GetData_NIDAQ_Widget}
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
    widget.start_get_data.released.emit()


def expected_taps(kind, window="hamming"):
    if kind in ("bandpass", "bandstop"):
        return firwin(11, [2 / NYQUIST, 4 / NYQUIST], window=window, pass_zero=kind)
    return firwin(11, 3 / NYQUIST, window=window, pass_zero=kind)


# Cutoffs below 5 Hz, the Nyquist frequency of the acquisition, so they stay valid once B35 is fixed.
FIR = dict(order_fir="11", cutoff_fir="3", fc1_line="2", fc2_line="4")


@pytest.mark.parametrize("kind", ["lowpass", "highpass", "bandpass", "bandstop"])
@pytest.mark.parametrize("board", TABS)
def test_fir(tab, load, errors, board, kind):
    widget = tab(board, type_box=kind, **FIR)
    start(widget)
    data = widget.received[0]
    ch = data.channels[0]
    np.testing.assert_allclose(data.data_filtered[ch], lfilter(expected_taps(kind), 1, data.data[ch]))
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
        board, type_filter="IIR", designbox_iir=design, typebox_iir="lowpass",
        order_iir="2", cutoff_iir="3", rp="2", rs="30",
    )
    start(widget)
    data = widget.received[0]
    ch = data.channels[0]
    b, a = DESIGNS[design](3 / NYQUIST, "lowpass")
    np.testing.assert_allclose(data.data_filtered[ch], lfilter(b, a, data.data[ch]))


@pytest.mark.parametrize("kind", ["FIR", "IIR"])
@pytest.mark.parametrize("board", TABS)
def test_frequency_response(tab, qtbot, board, kind):
    widget = tab(board, type_filter=kind, yes_fr=True, order_iir="2", cutoff_iir="3", **FIR)
    with qtbot.capture_exceptions() as raised:
        start(widget)
    assert not raised and plt.get_fignums()


def spectra(tab, board, kind):
    """Run a filtered acquisition with the frequency response; return data and figures."""
    widget = tab(board, type_filter=kind, yes_fr=True, order_iir="2", cutoff_iir="3", **FIR)
    start(widget)
    data = widget.received[0]
    ch = data.channels[0]
    return data.data[ch], data.data_filtered[ch], [plt.figure(n) for n in plt.get_fignums()]


@pytest.mark.parametrize("kind", ["FIR", "IIR"])
@pytest.mark.parametrize("board", TABS)
def test_spectrum_magnitudes(tab, board, kind):
    raw, filtered, figures = spectra(tab, board, kind)
    assert len(figures) == 1
    for axis, signal in zip(figures[0].axes, (raw, filtered)):
        magnitude = np.abs(np.fft.fft(signal))[: len(signal) // 2]
        if kind == "FIR":  # the FIR plot is normalised, the IIR one is not
            magnitude = magnitude / magnitude.max() * 100
        np.testing.assert_allclose(axis.lines[0].get_ydata(), magnitude, rtol=1e-4, atol=1e-4)


@pytest.mark.parametrize("kind", ["FIR", "IIR"])
@pytest.mark.parametrize("board", TABS)
def test_spectrum_frequencies(tab, board, kind):
    raw, _, figures = spectra(tab, board, kind)
    frequencies = np.fft.fftfreq(len(raw), TS)[: len(raw) // 2]
    np.testing.assert_allclose(figures[0].axes[0].lines[0].get_xdata(), frequencies, rtol=1e-4)


def test_iir_spectrum_names_the_channel(tab):
    _, _, figures = spectra(tab, "nidaq", "IIR")
    assert "ai0" in figures[0].axes[0].get_title()


@pytest.mark.parametrize("board", TABS)
def test_cutoff_is_in_hertz(tab, load, board):
    start(tab(board, order_fir="11", cutoff_fir="1"))
    np.testing.assert_allclose(load("filter_coeffs.dat"), firwin(11, 1, fs=1 / TS), atol=1e-6)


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
            board, type_filter="IIR", designbox_iir="Chebyshev Type I",
            order_iir="2", cutoff_iir="3", rp="0.5",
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
    "design, disabled", [("Chebyshev Type I", "rs"), ("Chebyshev Type II", "rp"), ("Elliptic", None)]
)
def test_unused_ripple_is_disabled(qtbot, design, disabled):
    window = digital_filters_nidaq_widget.Digital_Filters_NIDAQ_Widget()
    qtbot.addWidget(window)
    window.designbox_iir.setCurrentText("Butterworth")
    window.designbox_iir.setCurrentText(design)
    assert [n for n in ("rp", "rs") if not getattr(window, n).isEnabled()] == ([disabled] if disabled else [])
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
@pytest.mark.parametrize("board", TABS)
def test_fir_even_order_is_adjusted_for_highpass_and_bandstop(tab, qtbot, load, board, kind):
    """Even FIR order (e.g. default 10) must be incremented to odd for highpass/bandstop (B72)."""
    widget = tab(board, type_box=kind, order_fir="10", cutoff_fir="3", fc1_line="2", fc2_line="4")
    with qtbot.capture_exceptions() as raised, pytest.warns(UserWarning, match="odd"):
        start(widget)
    assert not raised and widget.received
    assert len(load("filter_coeffs.dat")) == 11


@pytest.mark.parametrize("kind", ["FIR", "IIR"])
@pytest.mark.parametrize("board", TABS)
def test_frequency_response_works_when_save_is_no(tab, qtbot, monkeypatch, errors, board, kind):
    """plot_frequency_response must not read .dat files from disk when Save=No (B73)."""
    import matplotlib.pyplot as plt

    figures = []
    monkeypatch.setattr(plt, "show", lambda *a, **k: figures.extend(map(plt.figure, plt.get_fignums())))
    extra = (
        dict(type_filter="FIR", order_fir="11", cutoff_fir="3")
        if kind == "FIR"
        else dict(type_filter="IIR", designbox_iir="Butterworth", order_iir="2", cutoff_iir="3")
    )
    widget = tab(board, yes_fr=True, **extra)
    widget.no_save_radio.setChecked(True)
    with qtbot.capture_exceptions() as raised:
        start(widget)
    assert not raised and figures and not errors
    plt.close("all")

    # The same acquisition with a failing board: nothing is plotted or returned.
    def fail(*args):
        raise OSError("device unplugged")

    firmware = iter([True, False])  # detected by the tab, lost when the acquisition starts
    monkeypatch.setattr(GetData, "_verify_arduino_firmware", lambda self: next(firmware))
    monkeypatch.setattr(fakes.FakeTask, "read", fail)
    figures.clear()
    widget.received.clear()
    with qtbot.capture_exceptions() as raised, pytest.warns(UserWarning):
        start(widget)
    assert not raised and not figures and not widget.received
    assert "Acquisition failed" in errors[0]


def test_iir_frequency_response_guards_short_data(tab, monkeypatch, tmp_path):
    """plot_frequency_response must not crash with IndexError for IIR when x.size < 2 (B73)."""
    from pydaq.guis.gui_helpers import plot_frequency_response

    widget = tab("arduino", yes_fr=True, type_filter="IIR", designbox_iir="Butterworth", order_iir="2", cutoff_iir="3")
    widget.b, widget.a = butter(2, 3 / NYQUIST, btype="lowpass")
    np.savetxt(tmp_path / "time.dat", [0.0])
    np.savetxt(tmp_path / "data.dat", [1.0])
    np.savetxt(tmp_path / "data_filtered.dat", [1.0])
    plot_frequency_response(widget)
