"""Short real-time runs: the benchmarks measure the clock itself."""

import threading

import pytest

from pydaq.guis import benchmarking_widget


@pytest.fixture(params=["arduino", "nidaq"])
def widget(request, qtbot, arduino, nidaq):
    cls = "BenchmarkingWidget" if request.param == "arduino" else "BenchmarkingNIWidget"
    window = getattr(benchmarking_widget, cls)()
    qtbot.addWidget(window)
    return window


def test_widget_reports_a_stable_period(widget):
    widget.inicialize_benchmarking(period_s=[0.02], duration_s=0.2, allowed_delay_percent=100)
    text = widget.value_beench.toPlainText()
    assert "Target Ts: 0.02000 s" in text


def test_widget_without_valid_readings(widget, capsys):
    widget.inicialize_benchmarking(period_s=[1], duration_s=0.01)
    assert "No valid readings" in capsys.readouterr().out


def test_widget_reload_keeps_selection(widget):
    before = widget.device_box.currentText()
    reload = getattr(widget, "update_com_ports", None) or widget.update_nidaq_devices
    reload()
    assert widget.device_box.currentText() == before
    widget.close_window()


def test_arduino_widget_with_busy_port(qtbot, arduino):
    window = benchmarking_widget.BenchmarkingWidget()
    qtbot.addWidget(window)
    arduino.fail_open = True
    with pytest.warns(UserWarning, match="not possible to open"):
        window.inicialize_benchmarking(period_s=[0.01], duration_s=0.05)


def test_nidaq_widget_without_driver(qtbot, nidaq, no_driver):
    window = benchmarking_widget.BenchmarkingNIWidget()
    qtbot.addWidget(window)
    window.inicialize_benchmarking()
    assert window.device_box.count() == 0 and "not found" in window.value_beench.toPlainText()


def test_arduino_benchmark_aborts_immediately_without_port(qtbot, arduino):
    """BenchmarkingWidget must return immediately if no serial port is selected (B79)."""
    window = benchmarking_widget.BenchmarkingWidget()
    qtbot.addWidget(window)
    window.device_box.clear()
    with pytest.warns(UserWarning, match="No valid serial port"):
        window.inicialize_benchmarking(period_s=[0.05], duration_s=0.1)
    assert not hasattr(window, "ser")


def test_nidaq_benchmark_aborts_without_channel_and_closes_task_on_error(qtbot, monkeypatch, nidaq):
    """BenchmarkingNIWidget must abort without channel and close task if add_ai_voltage_chan fails (B79)."""
    import fakes

    window = benchmarking_widget.BenchmarkingNIWidget()
    qtbot.addWidget(window)
    window.device_box.clear()
    window.inicialize_benchmarking(period_s=[0.05], duration_s=0.1)
    assert len(nidaq.tasks) == 0

    window.update_nidaq_devices()
    real_task = benchmarking_widget.nidaqmx.Task

    def failing_chan_task():
        task = real_task()
        task.ai_channels.add_ai_voltage_chan = lambda *a, **k: (_ for _ in ()).throw(OSError("bad channel"))
        return task

    monkeypatch.setattr(benchmarking_widget.nidaqmx, "Task", failing_chan_task)
    window.inicialize_benchmarking(period_s=[0.05], duration_s=0.1)
    assert len(nidaq.tasks) == 1 and nidaq.closed == 1


def test_benchmark_async_qthread_runs_and_cancels_cleanly(widget, qtbot):
    """Benchmarking widgets must run asynchronously in QThread and stop cleanly on close."""
    widget.start_benchmark_async(period_s=[0.02], duration_s=0.15, allowed_delay_percent=100)
    assert not widget.start_button.isEnabled()
    qtbot.waitUntil(widget.start_button.isEnabled, timeout=5000)
    assert "Target Ts: 0.02000 s" in widget.value_beench.toPlainText()

    # Start a long run and cancel immediately via stop_benchmark/close_window
    widget.start_benchmark_async(period_s=[0.05], duration_s=10.0, allowed_delay_percent=100)
    widget.close_window()
    assert not widget._worker.isRunning()


def test_benchmark_failure_is_reported_and_start_is_available_again(qtbot, arduino, monkeypatch):
    """A board unplugged during the run makes close() fail."""
    window = benchmarking_widget.BenchmarkingWidget()
    qtbot.addWidget(window)
    monkeypatch.setattr(benchmarking_widget, "_show_benchmark_plot", lambda *args: None)

    def unplugged():
        arduino.is_open = False
        raise OSError("device unplugged")

    monkeypatch.setattr(arduino, "close", unplugged)
    window.start_benchmark_async(period_s=[0.02], duration_s=0.1)
    qtbot.waitUntil(window.start_button.isEnabled, timeout=5000)
    assert "device unplugged" in window.value_beench.toPlainText()


def test_benchmark_thread_does_not_read_the_interface(widget, qtbot, monkeypatch):
    threads = []
    current_data = widget.device_box.currentData
    monkeypatch.setattr(
        widget.device_box, "currentData", lambda: (threads.append(threading.current_thread()), current_data())[1]
    )
    widget.start_benchmark_async(period_s=[0.02], duration_s=0.1, allowed_delay_percent=100)
    qtbot.waitUntil(widget.start_button.isEnabled, timeout=5000)
    assert threads == [threading.main_thread()]


def test_cancel_button_stops_the_benchmark(widget, qtbot, monkeypatch):
    plots = []
    monkeypatch.setattr(benchmarking_widget, "_show_benchmark_plot", lambda *args: plots.append(args))
    assert not widget.cancel_button.isEnabled()
    widget.start_benchmark_async(period_s=[0.02, 1], duration_s=3600)
    assert widget.cancel_button.isEnabled()
    qtbot.wait(100)
    widget.cancel_button.click()
    qtbot.waitUntil(widget.start_button.isEnabled, timeout=1000)
    text = widget.value_beench.toPlainText()
    assert "cancelled" in text and "Target Ts" not in text  # the interrupted period is not a result
    assert not plots and not widget.cancel_button.isEnabled()


def test_open_loop_hardware_timed_benchmark(widget, arduino, nidaq):
    """Open-loop mode must benchmark hardware-timed streaming (Arduino S: / NI-DAQ buffered AI)."""
    widget.inicialize_benchmarking(
        duration_s=0.1,
        mode="open_loop",
        open_loop_rates=[500, 1000],
    )
    text = widget.value_beench.toPlainText()
    assert "Max safe Open-Loop rate" in text
    if isinstance(widget, benchmarking_widget.BenchmarkingWidget):
        assert any(cmd.startswith("S:") for cmd in arduino.sent)
    else:
        assert any(t.timing.configured for t in nidaq.tasks)


def test_both_modes_report_open_and_closed_loop_summaries(widget, monkeypatch):
    """mode='both' must report both Open-Loop and Closed-Loop max safe rates."""
    monkeypatch.setattr(benchmarking_widget, "_show_benchmark_plot", lambda *a: None)
    widget.inicialize_benchmarking(
        period_s=[0.02],
        duration_s=0.15,
        allowed_delay_percent=100,
        mode="both",
        open_loop_rates=[500],
    )
    text = widget.value_beench.toPlainText()
    assert "Max safe Open-Loop rate" in text
    assert "Max safe Closed-Loop rate" in text

