"""Short real-time runs: the benchmarks measure the clock itself."""

import pytest

from pydaq.guis import benchmarking_nidaq_widget, benchmarking_widget


def test_nidaq_function(nidaq, capsys):
    benchmarking_nidaq_widget.benchmark_nidaq(periods_ms=[20, 0.000001], duration_s=0.1)
    out = capsys.readouterr().out
    assert "safely use Ts = 20 ms" in out and "FAIL" in out
    assert nidaq.closed == 2 and nidaq.tasks[0].ai_channels.names == ["Dev1/ai0"]


def test_nidaq_function_without_driver(monkeypatch, nidaq):
    monkeypatch.setattr(benchmarking_nidaq_widget, "NIDAQ_AVAILABLE", False)
    with pytest.warns(UserWarning, match="drivers not found"):
        benchmarking_nidaq_widget.benchmark_nidaq()
    assert not nidaq.tasks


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


def test_nidaq_widget_without_driver(qtbot, monkeypatch, nidaq):
    monkeypatch.setattr(benchmarking_widget, "NIDAQ_AVAILABLE", False)
    window = benchmarking_widget.BenchmarkingNIWidget()
    qtbot.addWidget(window)
    window.inicialize_benchmarking()
    assert window.device_box.count() == 0 and "not found" in window.value_beench.toPlainText()
