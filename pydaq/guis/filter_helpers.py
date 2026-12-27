"""Digital filter design and frequency-response plotting helpers for PYDAQ GUIs."""

import os

import numpy as np
from PySide6.QtWidgets import QToolBar
from scipy import signal

from .realtime_plot import RealtimePlotWindow


def apply_filter_config(widget, data):
    """Store digital filter parameters emitted by the filter configuration dialog."""
    widget.filter = data["filter"]
    widget.filter_settings = dict(data)

    # The legacy signal key carries the order entered in the editor.
    widget.orderfir = int(data["numtaps_fir"])
    widget.cutofffir = float(data["Cutoff"])
    widget.fc1 = float(data["Fc1"])
    widget.fc2 = float(data["Fc2"])
    widget.design = data["design"]
    widget.type = data["type"]
    widget.fr = data["fr"]

    # IIR parameters
    widget.orderiir = int(data["numtaps_iir"])
    widget.cutoffiir = float(data["Cutoff_iir"])
    widget.fc1_iir = float(data["Fc1_iir"])
    widget.fc2_iir = float(data["Fc2_iir"])
    widget.design_iir = data["design_iir"]
    widget.type_irr = data["type_iir"]
    widget.rp = float(data["rp"])
    widget.rs = float(data["rs"])


class FirOrderError(ValueError):
    """The requested order cannot realize the selected FIR response."""


def design_filter(config, fs, *, preview=False):
    """Use the same coefficients for the editor, Arduino and NI-DAQ."""
    fir = config.filter == "FIR"
    kind = config.type if fir else config.type_irr
    order = config.orderfir if fir else config.orderiir
    if fir and order < 1:
        raise FirOrderError("Enter a positive FIR order.")
    if fir and kind in ("highpass", "bandstop") and order % 2:
        raise FirOrderError(f"FIR {kind} requires an even order to pass the Nyquist frequency.")
    if preview and not 1 <= order <= (8192 if fir else 32):
        raise ValueError("Order outside the interactive preview range.")
    if kind in ("bandpass", "bandstop"):
        cutoff = [config.fc1, config.fc2] if fir else [config.fc1_iir, config.fc2_iir]
    else:
        cutoff = config.cutofffir if fir else config.cutoffiir
    wn = np.asarray(cutoff) / (0.5 * fs)
    if fir:
        numtaps = order + 1
        windows = {
            "Blackman": "blackman",
            "Hamming": "hamming",
            "Hann": "hann",
            "Bartlett-Hann": "barthann",
            "Kaiser": ("kaiser", 5.0),
            "Gauss": ("gaussian", max(1.0, numtaps / 6.0)),
        }
        return signal.firwin(
            numtaps, wn, window=windows.get(config.design, config.design), pass_zero=kind
        )
    if config.design_iir == "Chebyshev Type I":
        return signal.cheby1(order, config.rp, wn, btype=kind)
    if config.design_iir == "Chebyshev Type II":
        return signal.cheby2(order, config.rs, wn, btype=kind)
    if config.design_iir == "Butterworth":
        return signal.butter(order, wn, btype=kind)
    return signal.ellip(order, config.rp, config.rs, wn, btype=kind)


def filter_phase_data(frequency, response, magnitude):
    """Break the wrapped phase curve at jumps and effectively zero gain."""
    phase = np.angle(response, deg=True)
    phase[~np.isfinite(magnitude) | (magnitude <= 1e-12)] = np.nan
    wraps = np.flatnonzero(np.abs(np.diff(phase)) > 180) + 1
    return np.insert(frequency, wraps, frequency[wraps]), np.insert(phase, wraps, np.nan)


def add_filter_phase_panel(plot, frequency_panel):
    phase_panel = plot.add_panel("phase", ylabel="Phase (°)", link_x_to=frequency_panel)
    # Add the label after the plot style disables automatic SI scaling.
    axis = phase_panel.getAxis("bottom")
    axis.setLabel("Frequency (Hz)", color=axis.textPen().color().name())
    phase_panel.setDownsampling(auto=False)
    curve = plot.add_curve("phase", "phase", label="Phase")
    curve.setData([], [], connect="finite", antialias=True)


def _load_frequency_response_arrays(widget, data_acquisition_obj, show_error):
    if (
        data_acquisition_obj is not None
        and isinstance(getattr(data_acquisition_obj, "time_var", None), dict)
        and any(data_acquisition_obj.time_var.values())
    ):
        ch_list = list(data_acquisition_obj.channels)
        ni_clock = getattr(data_acquisition_obj, "ni_timing", None)
        if ni_clock and (
            ni_clock.error
            or ni_clock.dropped
            or not ni_clock.regular(data_acquisition_obj.time_var[ch_list[0]])
        ):
            show_error("Irregular sampling. Repeat acquisition before frequency analysis.")
            return None
        if getattr(data_acquisition_obj, "timing", None) and not data_acquisition_obj.timing.valid:
            show_error("Irregular sampling. Repeat acquisition before frequency analysis.")
            return None
        x = np.column_stack(
            [np.asarray(data_acquisition_obj.time_var[ch], dtype=float) for ch in ch_list]
        )
        y2 = np.column_stack(
            [np.asarray(data_acquisition_obj.data[ch], dtype=float) for ch in ch_list]
        )
        y = np.column_stack(
            [np.asarray(data_acquisition_obj.data_filtered[ch], dtype=float) for ch in ch_list]
        )
    else:
        base_path = str(getattr(widget, "last_saved_path", None) or widget.path_line_edit.text())
        x = np.loadtxt(os.path.join(base_path, "time.dat"))
        y = np.loadtxt(os.path.join(base_path, "data_filtered.dat"))
        y2 = np.loadtxt(os.path.join(base_path, "data.dat"))

    if x.size < 2 or x.shape[0] < 2:
        show_error(
            "The frequency response needs at least two samples. Increase the session duration."
        )
        return None

    x = x.reshape(-1, 1) if x.ndim == 1 else x
    y = y.reshape(-1, 1) if y.ndim == 1 else y
    y2 = y2.reshape(-1, 1) if y2.ndim == 1 else y2
    return x, y, y2


def plot_frequency_response(widget, use_selected_channels_for_iir=True, data_acquisition_obj=None):
    """Plot original and filtered frequency spectra for each acquired channel."""
    from .gui_helpers import show_error

    if not widget.fr:
        return

    is_fir = widget.filter == "FIR"
    loaded = _load_frequency_response_arrays(widget, data_acquisition_obj, show_error)
    if loaded is None:
        return
    x, y, y2 = loaded

    num_channels = y2.shape[1]
    intervals = np.diff(x, axis=0)
    ts = float(np.median(intervals))
    if ts <= 0 or not np.all(np.abs(intervals - ts) <= max(16e-6, 0.1 * ts)):
        show_error("Irregular sampling. Repeat acquisition before frequency analysis.")
        return
    fs = 1 / ts

    b, a = (widget.fir_coeff, 1.0) if is_fir else (widget.b, widget.a)
    response_f, response = signal.freqz(b, a, worN=512, fs=fs)
    channels_selected = (
        widget.get_selected_channels() if (is_fir or use_selected_channels_for_iir) else None
    )

    def spectrum(column):
        magnitude = np.abs(np.fft.rfft(column))[: len(column) // 2]
        if is_fir:
            # Percent of the peak; a constant zero signal has no peak to divide by
            peak = magnitude.max()
            magnitude = magnitude / peak * 100 if peak > 0 else magnitude
        return magnitude

    freqs = np.fft.rfftfreq(y2.shape[0], 1 / fs)[: y2.shape[0] // 2]
    win = RealtimePlotWindow(title="PYDAQ - Frequency Response", size=(900, 840))
    unit = "Magnitude (%)" if is_fir else "Magnitude"
    win.plot_widget.add_panel("orig", ylabel=unit, title="Original signal")
    win.plot_widget.add_panel("filt", ylabel=unit, title="Filtered signal", link_x_to="orig")
    win.plot_widget.add_panel("filter", ylabel="Gain", title="Filter response", link_x_to="orig")
    add_filter_phase_panel(win.plot_widget, "orig")
    magnitude = np.abs(response)
    linear = {"filter": (response_f, magnitude)}
    for i in range(num_channels):
        if channels_selected is not None:
            ch_name = channels_selected[i] if i < len(channels_selected) else f"CH {i}"
        else:
            ch_name = (
                widget.channels[i]
                if hasattr(widget, "channels") and i < len(widget.channels)
                else f"CH {i}"
            )
        linear[f"orig:{ch_name}"] = (freqs, spectrum(y2[:, i]))
        linear[f"filt:{ch_name}"] = (freqs, spectrum(y[:, i]))
        win.plot_widget.add_curve("orig", f"orig:{ch_name}", label=ch_name)
        win.plot_widget.add_curve("filt", f"filt:{ch_name}", label=ch_name)
    win.plot_widget.add_curve("filter", "filter", label="|H(f)|")
    win.plot_widget.update_curve("phase", *filter_phase_data(response_f, response, magnitude))

    def draw(decibels):
        for curve_id, (f, mag) in linear.items():
            # Floor at 1e-12 so silent bins stay finite in dB
            values = 20 * np.log10(np.maximum(mag, 1e-12)) if decibels else mag
            win.plot_widget.update_curve(curve_id, f, values)
        for name in ("orig", "filt"):
            win.plot_widget.set_panel_ylabel(name, "Magnitude (dB)" if decibels else unit)
        win.plot_widget.set_panel_ylabel("filter", "Gain (dB)" if decibels else "Gain")

    bar = win.findChild(QToolBar)
    decibels = bar.addAction("dB")
    bar.insertAction(next(a for a in bar.actions() if a.text() == "Save PNG…"), decibels)
    decibels.setCheckable(True)
    decibels.toggled.connect(draw)
    draw(False)
    win.show_blocking()
    return win
