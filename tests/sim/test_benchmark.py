"""The Performance Benchmark window, on simulated boards and in real time."""

import threading

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from pydaq.guis import benchmarking_widget
from pydaq.guis.benchmarking_widget import format_period, format_rate

FAST = dict(stream_s=0.2, probe_s=0.2, check_s=0.2)


@pytest.fixture(params=["arduino", "nidaq"])
def widget(request, qtbot, arduino, nidaq):
    cls = "BenchmarkingWidget" if request.param == "arduino" else "BenchmarkingNIWidget"
    window = getattr(benchmarking_widget, cls)()
    qtbot.addWidget(window)
    return window


def run(widget, qtbot, **durations):
    widget.start_benchmark_async(**(durations or FAST))
    qtbot.waitUntil(widget.start_button.isEnabled, timeout=15000)
    return widget.status.text()


@pytest.mark.parametrize(
    "seconds, text", [(0.00024, "0.24 ms"), (0.002, "2 ms"), (5e-5, "50 µs"), (1.5, "1.5 s"), (0.0125, "12.5 ms")]
)
def test_periods_are_written_in_the_unit_that_reads_best(seconds, text):
    assert format_period(seconds) == text


@pytest.mark.parametrize("hz, text", [(4166.67, "4.17 kHz"), (500, "500 Hz"), (25000, "25 kHz")])
def test_rates_are_written_in_the_unit_that_reads_best(hz, text):
    assert format_rate(hz) == text


def test_the_answers_come_first(widget, qtbot):
    widget.show()
    status = run(widget, qtbot)
    assert "Host paced" in status
    if isinstance(widget, benchmarking_widget.BenchmarkingNIWidget):
        assert "[simulated]" in status
    for card in (widget.acquisition_card, widget.control_card):
        assert card.value.text().startswith("Ts ≥ ")
    assert widget.histogram.isVisible()
    report = widget.value_beench.toPlainText()
    assert "Acquisition" in report and "Control" in report and "Round trip" in report
    assert "without the real-time plot" in report  # the plot adds load that the check does not have
    widget.copy_button.click()
    assert QApplication.clipboard().text() == report


def test_control_histogram_uses_confirmed_cycles_including_outliers(widget, qtbot):
    widget.show()
    from types import SimpleNamespace
    from pydaq.utils.benchmark import ControlResult, PeriodCheck, summarize_round_trip

    probe = [.001, .002]
    for period, unit in ((200e-6, "µs"), (.02, "ms")):
        samples = (period / 2,) * 199 + (period * 2,)
        check = PeriodCheck(period, 200, .005, 0., durations_s=samples)
        control = ControlResult(summarize_round_trip(probe), (check,), probe)
        result = SimpleNamespace(control=control, output="out", timing="clocked")
        widget._plot_control(result)
        items = widget.histogram.getPlotItem().items
        markers = [item.value() for item in items if isinstance(item, benchmarking_widget.pg.InfiniteLine)]
        assert sorted(markers) == pytest.approx([period / 2, period])
        bars = next(item for item in items if isinstance(item, benchmarking_widget.pg.BarGraphItem))
        assert sum(bars.opts["height"]) == check.cycles
        assert max(bars.opts["x1"]) >= max(samples)
        label = widget.histogram.getAxis("bottom").labelString()
        assert f"({unit})" in label and "x0.001" not in label
        assert ("ADC" if widget.board == "Arduino" else "Host") in label

    result.output = None
    widget._plot_control(result)
    assert widget.histogram.isHidden() and not widget.histogram.getPlotItem().items
    result.output = "out"
    result.control = ControlResult(control.round_trip, (check,), probe, verified_s=period, adaptive=True)
    widget._plot_control(result)
    assert widget.histogram.isHidden()


def test_details_are_folded_until_asked_for(widget, qtbot):
    widget.show()
    run(widget, qtbot)
    assert not widget.value_beench.isVisible()
    widget.details_button.click()
    assert widget.value_beench.isVisible()


def test_the_inputs_chosen_are_the_inputs_measured(widget, qtbot, arduino, nidaq):
    widget.inputs.setValue(2)
    run(widget, qtbot)
    if isinstance(widget, benchmarking_widget.BenchmarkingWidget):
        assert any(cmd.startswith("P:3,0|9:0") for cmd in arduino.sent)
        assert "A0, A1" in widget.value_beench.toPlainText()
    else:
        assert nidaq.tasks[0].ai_channels.names == ["Dev1/ai0", "Dev1/ai1"]


def test_the_output_written_is_announced(widget):
    expected = "D9" if isinstance(widget, benchmarking_widget.BenchmarkingWidget) else "first analog output"
    assert expected in widget.notice.text()


def test_cancel_button_stops_the_benchmark(widget, qtbot, monkeypatch):
    import fakes

    # Pause at the first real chunk request so an unpaced fake cannot starve Qt.
    driver = fakes.FakeArduino if isinstance(widget, benchmarking_widget.BenchmarkingWidget) else fakes.FakeTask
    read = driver.read
    reading, release = threading.Event(), threading.Event()

    def read_chunk(*args, **kwargs):
        reading.set()
        assert release.wait(5)
        return read(*args, **kwargs)

    monkeypatch.setattr(driver, "read", read_chunk)
    widget.show()
    widget.start_benchmark_async(**FAST)
    try:
        qtbot.waitUntil(reading.is_set, timeout=3000)
        assert widget.cancel_button.isEnabled() and not widget.start_button.isEnabled()
        widget.cancel_button.click()
    finally:
        release.set()
    qtbot.waitUntil(widget.start_button.isEnabled, timeout=5000)
    assert widget.status.text() == "Benchmark cancelled."
    assert widget.acquisition_card.value.text() == "—" and not widget.histogram.isVisible()
    assert not widget.cancel_button.isEnabled()


def test_close_stops_a_running_benchmark(widget):
    widget.start_benchmark_async(stream_s=3600, probe_s=3600, check_s=3600)
    widget.close_window()
    assert not widget._worker.isRunning()


def test_benchmark_thread_does_not_read_the_interface(widget, qtbot, monkeypatch):
    threads = []
    current_data = widget.device_box.currentData
    monkeypatch.setattr(
        widget.device_box, "currentData", lambda: (threads.append(threading.current_thread()), current_data())[1]
    )
    run(widget, qtbot)
    assert threads == [threading.main_thread()]


def test_widget_reload_keeps_selection(widget):
    before = widget.device_box.currentText()
    reload = getattr(widget, "update_com_ports", None) or widget.update_nidaq_devices
    reload()
    assert widget.device_box.currentText() == before


def test_without_a_device_nothing_starts(widget, arduino, nidaq):
    widget.device_box.clear()
    widget.start_benchmark_async(**FAST)
    assert widget.start_button.isEnabled() and widget._worker is None
    assert "Select a device" in widget.status.text()
    assert not arduino.sent and not nidaq.tasks


@pytest.mark.parametrize("response", ["accept", "decline", "unplug"])
def test_missing_firmware_offers_setup_for_the_tested_port(
        qtbot, arduino, equal_boards, monkeypatch, response):
    window = benchmarking_widget.BenchmarkingWidget()
    qtbot.addWidget(window)
    window.show()
    port = equal_boards[1].device
    window.device_box.setCurrentIndex(window.device_box.findData(port))
    arduino.legacy_firmware = response != "decline"
    arduino.timing_supported = False
    prompts = []

    def answer(parent, title, message, *args):
        prompts.append((message, arduino.is_open))
        if response == "unplug":
            equal_boards.pop()
        return QMessageBox.No if response == "decline" else QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", answer)
    run(window, qtbot)
    assert len(prompts) == 1
    message, busy = prompts[0]
    assert port in message and "firmware" in message and not busy
    from pydaq.guis.firmware_arduino_widget import FirmwareUploadWidget
    setup = window.findChild(FirmwareUploadWidget)
    if response == "accept":
        assert setup.isVisible() and setup.device_combo.currentData() == port
        assert setup.upload_button.isEnabled()
    else:
        assert setup is None or not setup.isVisible()


def test_busy_port_is_reported_and_start_is_available_again(qtbot, arduino, monkeypatch):
    prompts = []
    monkeypatch.setattr(QMessageBox, "question", lambda *args: prompts.append(args))
    window = benchmarking_widget.BenchmarkingWidget()
    qtbot.addWidget(window)
    window.show()
    arduino.fail_open = True
    assert "not possible to open COM1" in run(window, qtbot)
    assert not prompts
    assert window.acquisition_card.value.text() == "—"


def test_board_unplugged_during_the_run_is_reported(qtbot, arduino, monkeypatch):
    window = benchmarking_widget.BenchmarkingWidget()
    qtbot.addWidget(window)

    def unplugged():
        arduino.is_open = False
        raise OSError("device unplugged")

    monkeypatch.setattr(arduino, "close", unplugged)
    assert "device unplugged" in run(window, qtbot)


def test_nidaq_widget_without_driver(qtbot, nidaq, no_driver):
    window = benchmarking_widget.BenchmarkingNIWidget()
    qtbot.addWidget(window)
    assert window.device_box.count() == 0
    window.start_benchmark_async(**FAST)
    assert "Select a device" in window.status.text()


def test_period_that_never_passes_is_explained(qtbot, arduino, monkeypatch):
    import time

    import fakes

    real = fakes.FakeArduino.read

    def read(self, *args, **kwargs):
        if self._stream_mask:
            time.sleep(0.06)  # the board delivers half of what was asked
        return real(self, *args, **kwargs)

    monkeypatch.setattr(fakes.FakeArduino, "read", read)
    window = benchmarking_widget.BenchmarkingWidget()
    qtbot.addWidget(window)
    run(window, qtbot)
    assert window.acquisition_card.value.text() == "Not reached"
    assert "failed" in window.value_beench.toPlainText()
