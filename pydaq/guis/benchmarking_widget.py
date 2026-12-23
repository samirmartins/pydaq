"""Performance Benchmark window: the shortest sample period for acquisition and for control."""

import threading

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore as C, QtWidgets as W
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QFontDatabase, QIcon
from PySide6.QtWidgets import QApplication, QWidget

from pydaq.uis.ui_PyDAQ_Benchmarking import Ui_Form
from pydaq.utils.arduino_blocks import CLOCK_TOLERANCE_2M
from pydaq.utils.base import System, is_nidaq_available
from pydaq.utils.benchmark_boards import FirmwareRequired, benchmark_arduino, benchmark_nidaq

from .gui_helpers import list_serial_ports, port_label, restore_device

BENCHMARK_INTRO = ("Measures the sample periods this computer sustains with the selected board. "
                   "Use the result to choose a sample period without delays or lost samples.")
CONTEXT = ("WHAT IT MEASURES\n\n"
           "Acquisition: the shortest sample period the board streams without losing samples.\n\n"
           "Control: the shortest period this computer keeps while it reads the inputs and writes the "
           "output in every cycle.\n\n"
           "PYDAQ4 tests both ADC profiles and repeats the finalists. Cancel stops the test.")
LIMITS = {
    "timed stream": "timed acquisition only",
    "verified rate": "fastest passing acquisition test",
    "board": "limited by the board",
    "this computer": "limited by this computer",
    "fastest rate tried": "fastest rate tried, the driver does not report the maximum",
}
TEAL, RED = "#007574", "#B42318"


def format_period(seconds):
    """0.00024 -> '0.24 ms', 5e-05 -> '50 µs', 1.5 -> '1.5 s'."""
    if seconds >= 1:
        return f"{seconds:.3g} s"
    if seconds >= 1e-4:
        return f"{seconds * 1e3:.3g} ms"
    return f"{seconds * 1e6:.3g} µs"


def format_rate(hz):
    return f"{hz / 1e3:.3g} kHz" if hz >= 1e3 else f"{hz:.3g} Hz"


def _stream_failure(check):
    if check.error:
        return check.error
    if check.lost or check.corrupted:
        return f"{check.lost + check.corrupted} samples lost"
    if check.received < check.expected:
        return f"{check.expected - check.received} samples missing"
    return f"arrived at {format_rate(check.host_hz or check.measured_hz)}"


# Failures of the USB link, not of the rate under test.
CORRUPTED = ("CRC mismatch", "No valid reply", "lost block synchronization")


def _corrupted(error):
    return any(text in (error or "") for text in CORRUPTED)


def _link(baud):
    if not baud:
        return "native USB"
    return f"{baud / 1e6:g} Mbaud" if baud >= 1e6 else f"{baud / 1e3:g} kbaud"


def _stream_limit(checks, fastest):
    """The first failure past the fastest passing rate. A rate limit outranks a link error."""
    failed = [c for c in checks if not c.ok and c.rate_hz > fastest]
    first = min([c for c in failed if not _corrupted(c.error)] or failed, key=lambda c: c.rate_hz, default=None)
    if first is None:
        return "highest rate tested"
    reason = _stream_failure(first).removeprefix("Invalid PYDAQ4 stream: ")
    return "serial link" if "serial rate" in reason else reason


def _control_limit(control):
    failed = [c for c in control.checks if not c.ok and (not control.ts or c.ts < control.ts)]
    last = max([c for c in failed if not _corrupted(c.error)] or failed, key=lambda c: c.ts, default=None)
    if last is None:
        return "shortest period tested"
    return f"{last.error or f'{last.late:.1%} late'} at {format_period(last.ts)}"


def _acquisition_rows(result):
    yield "Data Acquisition / Filters", result.profiles
    if result.step_profiles:
        yield "Step Response", result.step_profiles
        yield "System Identification", result.identification_profiles


def _recommendation(profile):
    rate = profile.recommended_hz
    return f"{format_rate(rate)} ({format_period(1 / rate)})" if rate else "unconfirmed"


def _pydaq4_report(result):
    control, profiles, count = result.control, result.profiles, len(result.inputs)
    output = f"{result.output} held at 0 V" if result.output else "no output"
    drift = (result.tick_us - 1) * 100
    clock = f"{abs(drift):.2f}% {'slow' if drift >= 0 else 'fast'}"
    lines = [f"PYDAQ Benchmark · {result.board} · input{'s' if count > 1 else ''} {', '.join(result.inputs)} · {output}",
             f"Board clock {clock}, corrected in saved times · link "
             + " / ".join(dict.fromkeys(_link(p.baud) for p in profiles))]
    if abs(drift) > .5:
        lines.append(f"! Board clock {clock}: outside the usual oscillator tolerance."
                     + (" Sessions on this board use at most 1 Mbaud." if abs(drift) > CLOCK_TOLERANCE_2M * 100 else ""))
    if not result.calibrated:
        lines.append("! Not saved for this board: no stable device ID or no verified setting.")

    per_channel = " per channel" if count > 1 else ""
    lines += ["", f"Acquisition{per_channel} · each rate confirmed 3 × {format_period(profiles[0].trial_s)}",
              f"  {'':<15}{'Fastest':<12}{'Recommended':<21}Limited by"]
    for name, group in _acquisition_rows(result):
        if group is not profiles:
            lines.append(name + (" · binary, A0" if group is result.identification_profiles else " · digital"))
        for p in group:
            lines.append(f"  {p.name.capitalize():<15}{format_rate(p.peak_hz) if p.peak_hz else '—':<12}"
                         f"{_recommendation(p):<21}{_stream_limit(p.stream.checks, p.peak_hz or 0)}")
    totals = " · ".join(f"{p.name.capitalize()} {format_rate(p.recommended_hz * count)}"
                        for p in profiles if p.recommended_hz)
    if per_channel and totals:
        lines.append(f"  Total for {count} inputs (input only): {totals}")
    # The precision and performance profiles run the ADC at 125 kHz and 1 MHz.
    railed = {r.pin: r.mean for r in result.comparison if r.rails == 1}
    noise = {name: max(r.sd for r in result.comparison if r.khz == khz and r.pin not in railed)
             for name, khz in (("Precision", 125), ("Performance", 1000))
             if any(r.khz == khz and r.pin not in railed for r in result.comparison)}
    if noise:
        lines.append("  ADC noise (SD) " + " · ".join(f"{name} {sd:.1f} codes" for name, sd in noise.items()))
    for pin, mean in sorted(railed.items()):
        lines.append(f"  ! A{pin} at the {'5 V' if mean else '0 V'} rail: ADC noise not measured. "
                     "Use a steady input between the rails.")
    if profiles[0].recommended_hz:
        lines.append(f"  Input only: Use Precision unless you need more than {format_rate(profiles[0].recommended_hz)}.")

    lines += ["", "Control · PID + LQR + Data-Driven running together",
              f"  {'Fastest':<14}" + (f"{format_rate(1 / control.ts)} ({format_period(control.ts)})"
                                      if control.ts else "not reached")]
    if control.recommended_s and control.ts:
        last = control.checks[-1]
        lines.append(f"  {'Recommended':<14}{format_rate(1 / control.recommended_s)} "
                     f"({format_period(control.recommended_s)}) · "
                     f"{format_period(control.recommended_s - control.ts)} spare per cycle")
        span = f" · first to last input {format_period(last.scan_span_us / 1e6)}" if count > 1 else ""
        lines.append(f"  ADC to output p99 {format_period(last.action_us / 1e6)} · Python p99 "
                     f"{format_period(last.compute_us / 1e6)} · USB round trip "
                     f"{format_period(control.round_trip.median)}{span}")
    else:
        lines.append(f"  {'Recommended':<14}unconfirmed")
    lines += [f"  {'Limited by':<14}{_control_limit(control)}", ""]

    corrupted = sum(_corrupted(c.error) for _, group in _acquisition_rows(result) for p in group for c in p.stream.checks)
    corrupted += sum(_corrupted(c.error) for c in control.checks)
    if corrupted:
        lines.append(f"! {corrupted} corrupted transfer{'s' if corrupted > 1 else ''} (CRC or lost reply): "
                     "check the USB cable or port.")
    lines.append("Short trials without plots or filters. Test long or plotted experiments at their real duration.")
    return "\n".join(lines)


def report_text(result):
    """Plain-text report of a BenchmarkResult, to read in the window or paste elsewhere."""
    if result.profiles:
        return _pydaq4_report(result)
    stream, control = result.stream, result.control
    lines = [
        "PYDAQ Performance Benchmark",
        f"Board    {result.board}",
        f"Inputs   {', '.join(result.inputs)}",
        f"Output   {result.output} held at 0 during the test" if result.output else "Output   none, only reading",
        "",
        "Acquisition (the board times the samples)",
        f"  {'Rate':<12}{'Received':<16}Result",
    ]
    for check in stream.checks:
        verdict = "passed" if check.ok else f"failed: {_stream_failure(check)}"
        lines.append(f"  {format_rate(check.rate_hz):<12}{f'{check.received}/{check.expected}':<16}{verdict}")
        if check.p99_us is not None:
            lines.append(f"    ADC {format_rate(check.measured_hz)}, interval p99 {check.p99_us:g} µs, max {check.max_us:g} µs")
            if check.host_hz:
                lines.append(f"    Host delivery {format_rate(check.host_hz)}")
    lines.append(f"  Shortest Ts: {format_period(stream.ts)}" if stream.ts else "  Shortest Ts: not reached")

    rt = control.round_trip
    lines += [
        "",
        f"Control ({result.timing})",
        f"  Round trip: median {format_period(rt.median)}, 99% under {format_period(rt.p99)}, "
        f"slowest {format_period(rt.worst)}, {rt.cycles} cycles",
        f"  {'Ts':<12}{'Late':<8}{'Jitter (99%)':<20}Result",
    ]
    for check in control.checks:
        verdict = "passed" if check.ok else "failed"
        late = "—" if check.error else f"{check.late:.1%}"
        lines.append(f"  {format_period(check.ts):<12}{late:<8}{format_period(check.jitter):<20}{check.error or verdict}")
    lines.append(f"  Shortest Ts: {format_period(control.ts)}" if control.ts else "  Shortest Ts: not reached")
    if control.adaptive and control.ts:
        lines.append(f"  Fastest confirmed control · {format_rate(1 / control.ts)} "
                     f"({round(control.ts * 1e6)} µs) · three successful trials")
        if not control.recommended_s:
            lines.append("  Margin unconfirmed. No recommended control period.")
    if control.recommended_s:
        last = control.checks[-1]
        transport = f"{last.baud} baud" if last.baud else "native USB CDC"
        lines.append(f"  {transport} · requested {format_rate(1 / last.ts)}, measured {format_rate(last.measured_hz)}")
        lines.append(f"  ADC to action p99 {last.action_us:.1f} µs · Python work p99 {last.compute_us:.1f} µs · "
                     f"command to confirmation p99 {last.ack_us:.1f} µs")
        if len(result.inputs) > 1:
            lines.append(f"  First to last ADC channel p99 {last.scan_span_us:.1f} µs")
        lines.append("  Command confirmation includes USB, host scheduling and firmware. "
                     "These intervals overlap and cannot isolate the USB delay.")
        margin = control.recommended_s - control.ts
        lines.append(f"  Recommended control · {format_rate(1 / control.recommended_s)} "
                     f"({round(control.recommended_s * 1e6)} µs) · measured margin "
                     f"{format_period(margin)} (+{margin / control.ts:.1%} period)")
        lines.append("  The starting margin uses observed latency variation and scan jitter. "
                     "Only the margin grows after a failed recommendation.")
        lines.append("  No deadlines missed in the three final trials. Test the intended duration before use.")
    lines.append("  Measured without the real-time plot, which adds load. Near this Ts, leave some margin.")
    return "\n".join(lines)


class _BenchmarkThread(QThread):
    """Runs the benchmark away from the window, which only receives text and the result."""

    progress = Signal(str)
    finished_result = Signal(object)  # BenchmarkResult, None when cancelled, or the exception that ended it

    def __init__(self, run, parent=None):
        super().__init__(parent)
        self._run = run

    def run(self):
        try:
            result = self._run(self.progress.emit)
        except Exception as err:
            result = err
        self._run = None  # Release the window captured by the one-shot callback.
        self.finished_result.emit(result)  # always, because it enables the Start button again


class _Card(W.QFrame):
    """One answer: the shortest period for a kind of experiment."""

    def __init__(self, title, uses):
        super().__init__(objectName="benchmarkCard")
        layout = W.QVBoxLayout(self)
        heading = W.QLabel(title)
        heading.setStyleSheet("font-weight:bold; color:#16325F; letter-spacing:1px;")
        self.uses = uses
        self.used_by = used_by = W.QLabel(uses)
        used_by.setWordWrap(True)
        used_by.setStyleSheet("color:#526C83;")
        self.value = W.QLabel("—")
        self.detail = W.QLabel()
        self.detail.setWordWrap(True)
        for widget in (heading, used_by, self.value, self.detail):
            layout.addWidget(widget)
        self.setStyleSheet("QFrame#benchmarkCard {background:#F5F8FA; border:1px solid #91A6B6; border-radius:4px;}")
        self.clear()

    def clear(self):
        self.used_by.setText(self.uses)
        self.show_answer("—", "", ok=True)

    def show_answer(self, value, detail, ok):
        self.value.setText(value)
        self.value.setStyleSheet(f"font-size:24px; font-weight:bold; color:{TEAL if ok else RED};")
        self.detail.setText(detail)


class _BenchmarkWindow(QWidget, Ui_Form):
    board = ""
    max_inputs = 6

    def __init__(self):
        super().__init__()
        self.setupUi(self)
        from .presentation import editor_layout, style_dialog

        style_dialog(self)
        self.setWindowTitle(f"{self.board} Performance Benchmark")
        self.setWindowIcon(QIcon(":/imgs/imgs/favicon.ico"))
        self.label_2.setText(BENCHMARK_INTRO)
        self.reload_devices.setIcon(QIcon())
        self.reload_devices.setText("Refresh")
        self.reload_devices.setMaximumSize(16777215, 16777215)
        self._build_results()
        self.copy_button = W.QPushButton("Copy report")
        self.copy_button.setEnabled(False)
        editor_layout(self, f"Performance Benchmark   /   {self.board}",
                      [self.close_button, self.copy_button, self.cancel_button, self.start_button], CONTEXT, 980, 680)
        self.cancel_button.setEnabled(False)
        self.close_button.released.connect(self.close_window)
        self.start_button.released.connect(self.start_benchmark_async)
        self.cancel_button.released.connect(self.cancel_benchmark)
        self.copy_button.clicked.connect(lambda: QApplication.clipboard().setText(self.value_beench.toPlainText()))
        self.reload_devices.released.connect(self.refresh_devices)
        self._worker = None
        self._stop_event = threading.Event()
        self.refresh_devices()

    def _build_results(self):
        grid = self.gridLayout
        for widget in (self.value_beench, self.widget):
            grid.removeWidget(widget)
        self.widget.hide()  # its buttons move to the footer
        self.label.hide()  # the header already names the window

        self.inputs = W.QSpinBox(minimum=1, maximum=self.max_inputs, maximumWidth=70)
        self.horizontalLayout_2.setStretchFactor(self.device_box, 1)
        self.horizontalLayout_2.insertWidget(2, W.QLabel("Inputs"))
        self.horizontalLayout_2.insertWidget(3, self.inputs)
        self.notice = W.QLabel(wordWrap=True)
        self.inputs.valueChanged.connect(lambda n: self.notice.setText(self._notice(n)))
        self.notice.setText(self._notice(1))

        self.status = W.QLabel("Press Start to measure.")
        self.status.setWordWrap(True)
        self.progress = W.QProgressBar(minimum=0, maximum=0, textVisible=False, maximumHeight=8)
        self.progress.hide()

        cards = W.QHBoxLayout()
        self.acquisition_card = _Card(
            "ACQUISITION", "Data Acquisition, Digital Filters, Step Response, System Identification")
        self.control_card = _Card("CONTROL", "PID, LQR, Data-Driven Control")
        cards.addWidget(self.acquisition_card)
        cards.addWidget(self.control_card)

        self.histogram = pg.PlotWidget(background="w")
        self.histogram.setFixedHeight(200)
        # In seconds, so that pyqtgraph writes the prefix (µs, ms) that matches the ticks
        self.histogram.setLabel("left", "Cycles")
        for side in ("bottom", "left"):
            self.histogram.getAxis(side).setTextPen("#16325F")
        self.histogram.setMouseEnabled(x=False, y=False)
        self.histogram.hideButtons()
        self.histogram.hide()

        self.details_button = W.QToolButton(text="Show details", checkable=True)
        self.details_button.toggled.connect(self.value_beench.setVisible)
        self.details_button.toggled.connect(
            lambda shown: self.details_button.setText("Hide details" if shown else "Show details"))
        self.value_beench.setReadOnly(True)
        self.value_beench.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))  # the report has columns
        self.value_beench.setMinimumHeight(220)
        self.value_beench.hide()

        for row, item in enumerate((self.notice, self.status, self.progress, cards, self.histogram,
                                    self.details_button, self.value_beench), start=3):
            if isinstance(item, W.QLayout):
                grid.addLayout(item, row, 0)
            else:
                grid.addWidget(item, row, 0)
        grid.setRowStretch(row + 1, 1)  # spare height goes below the results, not between them

    # Board specific
    def _devices(self):
        """``(label, device)`` of each board that can be measured."""
        raise NotImplementedError

    def _notice(self, n_inputs):
        raise NotImplementedError

    def _run(self, device, n_inputs, stop_event, log, **durations):
        raise NotImplementedError

    def refresh_devices(self):
        selected = self.device_box.currentData()
        self.device_box.clear()
        for label, device in self._devices():
            self.device_box.addItem(label, device)
        restore_device(self.device_box, selected)

    def start_benchmark_async(self, **durations):
        if self._worker is not None and self._worker.isRunning():
            return
        device = self.device_box.currentData()
        if not device:
            self.status.setText("Select a device or refresh the list.")
            return
        n_inputs = self.inputs.value()
        stop = self._stop_event = threading.Event()
        self._show_result(None)
        self.status.setText("Starting...")
        self.progress.show()
        self.start_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self._worker = _BenchmarkThread(
            lambda log: self._run(device, n_inputs, stop, log, **durations), parent=self)
        self._worker.progress.connect(self.status.setText)
        self._worker.finished_result.connect(self._on_finished)
        self._worker.start()

    def _on_finished(self, result):
        self.progress.hide()
        self.start_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if result is None or self._stop_event.is_set():
            self.status.setText("Benchmark cancelled.")
        elif isinstance(result, Exception):
            self.status.setText(f"Could not finish: {result}")
        else:
            self._show_result(result)
            self.status.setText(f"{result.board} • {result.timing}")

    def _show_result(self, result):
        """Fill the cards, the histogram and the report, or clear them when ``result`` is None."""
        self._plot_control(result)
        self.copy_button.setEnabled(result is not None)
        if result is None:
            self.acquisition_card.clear()
            self.control_card.clear()
            self.value_beench.clear()
            return
        stream, control = result.stream, result.control
        if result.profiles and not result.step_profiles:
            self.acquisition_card.used_by.setText("Data Acquisition and Digital Filters only")
        if result.step_profiles:
            rows = ["<tr><th align='left'>Experiment</th><th>Precision</th><th>Performance</th></tr>"]
            for label, group in _acquisition_rows(result):
                cells = "".join(f"<td align='center'>{_recommendation(p).replace(' (', '<br>(')}</td>" for p in group)
                rows.append(f"<tr><td>{label}</td>{cells}</tr>")
            card = self.acquisition_card
            card.used_by.setText("Recommended rate and Ts per channel")
            card.value.setStyleSheet("font-size:13px; color:#16325F;")
            card.value.setText("<table width='100%' cellspacing='4'>" + "".join(rows) + "</table>")
            card.detail.setText("Digital step · Binary identification on A0. PWM may require a longer Ts.")
        elif result.profiles and result.profiles[0].recommended_hz:
            rate = result.profiles[0].recommended_hz
            self.acquisition_card.show_answer(
                f"Ts ≥ {format_period(1 / rate)}", f"{format_rate(rate)} · precision, inputs only. Update firmware for output tests.", ok=True)
        elif result.profiles and stream.ts:
            self.acquisition_card.show_answer(
                "Unconfirmed", f"{format_rate(1 / stream.ts)} peak · no verified margin", ok=False)
        elif stream.ts:
            self.acquisition_card.show_answer(
                f"Ts ≥ {format_period(stream.ts)}", f"{format_rate(1 / stream.ts)}, {LIMITS[stream.limit]}", ok=True)
        else:
            self.acquisition_card.show_answer(
                "Not reached", "Every period tried lost samples or ran late. See the details.", ok=False)
        if control.recommended_s:
            self.control_card.show_answer(
                f"Ts ≥ {format_period(control.recommended_s)}",
                f"{format_rate(1 / control.recommended_s)} recommended (short trial) · "
                f"{format_rate(1 / control.ts)} peak", ok=True)
        elif control.adaptive and control.ts:
            self.control_card.show_answer(
                "Unconfirmed", f"{format_rate(1 / control.ts)} peak · no verified margin", ok=False)
        elif control.ts:
            self.control_card.show_answer(
                f"Ts ≥ {format_period(control.ts)}",
                f"{format_rate(1 / control.ts)}, 99% of round trips under {format_period(control.round_trip.p99)}",
                ok=True)
        else:
            self.control_card.show_answer(
                "Not reached",
                f"Cycles ran late up to Ts = {format_period(control.checks[-1].ts)}. See the details.", ok=False)
        self.value_beench.setPlainText(report_text(result))

    def _plot_control(self, result):
        plot = self.histogram
        plot.clear()
        plot.hide()
        if not result or not result.output:
            return
        control = result.control
        ts = control.recommended_s if control.adaptive else control.ts
        if not ts or not control.checks:
            return
        check = control.checks[-1]
        samples = check.durations_s
        if not check.ok or check.ts != ts or len(samples) != check.cycles:
            return

        if result.timing == "Host paced":
            label = "Host control cycle duration"
        elif self.board == "Arduino":
            label = "ADC to output write latency"
        else:
            label = "Host latency from scan receipt to write completion"
        plot.setLabel("bottom", label, units="s")
        p99 = np.percentile(samples, 99)
        top = max(ts, max(samples)) * 1.25
        counts, edges = np.histogram(samples, bins=40, range=(0, top))
        plot.addItem(pg.BarGraphItem(x0=edges[:-1], x1=edges[1:], height=counts, brush=TEAL, pen=None))
        for name, value, color, position in (("Ts", ts, RED, .92), ("P99", p99, "#B45309", .76)):
            plot.addItem(pg.InfiniteLine(
                value, angle=90, pen=pg.mkPen(color, width=2, style=C.Qt.DashLine),
                label=f"{name} {format_period(value)}",
                labelOpts={"position": position, "color": color, "fill": "#FFFFFF"}))
        plot.setXRange(0, top, padding=0)
        plot.setYRange(0, max(counts) * 1.5, padding=0)
        plot.show()

    def cancel_benchmark(self):
        self.cancel_button.setEnabled(False)
        self._stop_event.set()

    def stop_benchmark(self):
        self._stop_event.set()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(3000)

    def close_window(self):
        self.close()

    def closeEvent(self, event):
        self.stop_benchmark()
        if self._worker is not None and self._worker.isRunning():
            event.ignore()
            self.status.setText("Waiting for the benchmark to release the device.")
            return
        super().closeEvent(event)


class BenchmarkingWidget(_BenchmarkWindow):
    firmware_setup = Signal(object)
    board = "Arduino"
    max_inputs = 6

    def __init__(self, com=None, *args):
        super().__init__()

    def _devices(self):
        return [(port_label(port), port.device) for port in list_serial_ports()]

    def _on_finished(self, result):
        super()._on_finished(result)
        if not isinstance(result, FirmwareRequired) or self._stop_event.is_set() or not self.isVisible():
            return
        port = result.port
        answer = W.QMessageBox.question(
            self, "Arduino firmware",
            f"PyDAQ could not detect compatible firmware on {port}.\n\n"
            "Open Hardware Setup to upload PYDAQ4? Check the board model before uploading. "
            "Uploading replaces the current sketch.",
            W.QMessageBox.Yes | W.QMessageBox.No, W.QMessageBox.No)
        if answer != W.QMessageBox.Yes:
            return

        from .firmware_arduino_widget import FirmwareUploadWidget
        editor = FirmwareUploadWidget(self, C.Qt.Window)
        editor.setAttribute(C.Qt.WA_DeleteOnClose)
        if editor.device_combo.findData(port) < 0:
            editor.deleteLater()
            W.QMessageBox.warning(self, "Arduino disconnected", f"Reconnect {port} and refresh the device list.")
            return
        editor.setWindowModality(C.Qt.ApplicationModal)
        self.firmware_setup.emit(editor)
        editor.select_port(port)
        editor.show()
        self.status.setText("After uploading the firmware, select Start to retry the benchmark.")

    def update_com_ports(self):
        self.refresh_devices()

    def _notice(self, n_inputs):
        inputs = "A0" if n_inputs == 1 else f"A0 to A{n_inputs - 1}"
        return f"During the test the board reads {inputs} and holds D9 at 0."

    def _run(self, device, n_inputs, stop_event, log, **durations):
        return benchmark_arduino(device, n_inputs, stop_event, log, **durations)


class BenchmarkingNIWidget(_BenchmarkWindow):
    board = "NI-DAQ"
    max_inputs = 32

    def __init__(self, nidaq_channel="Dev2/ai0", *args):
        super().__init__()

    def _devices(self):
        if not is_nidaq_available():
            return []
        return [(f"{chan.name} - {dev.product_type}", chan.name)
                for dev in System.local().devices for chan in dev.ai_physical_chans]

    def update_nidaq_devices(self):
        self.refresh_devices()

    def _notice(self, n_inputs):
        inputs = "the selected input" if n_inputs == 1 else f"{n_inputs} inputs from the selected one"
        return f"During the test the device reads {inputs} and holds its first analog output at 0 V."

    def _run(self, device, n_inputs, stop_event, log, **durations):
        return benchmark_nidaq(device, n_inputs, stop_event, log, **durations)
