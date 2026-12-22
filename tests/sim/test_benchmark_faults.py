"""Reproducible device timing limits, independent of the test host's speed."""

from dataclasses import replace
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

from pydaq.guis import benchmarking_widget as ui
from pydaq.utils import arduino_benchmark as avr, benchmark_boards as boards
from pydaq.utils.benchmark import ControlResult, PeriodCheck, summarize_round_trip


@pytest.fixture
def control():
    latencies = np.array([.0009, .001])
    check = PeriodCheck(.002, 16, 0., 0., measured_hz=500., action_us=17., compute_us=22., ack_us=700.)
    return ControlResult(summarize_round_trip(latencies), (check,), latencies)


def test_cancel_and_invalid_feedback_never_confirm_a_period(control):
    stop = Event()
    empty = replace(control, checks=())
    assert boards.verify_feedback(empty, None, stop) == (empty, "Host limit not reached")
    for timestamps in ([0.], [0., .6]):
        result, _ = boards.verify_feedback(control, lambda ts: ("trial", timestamps), stop)
        assert result.ts is None and all(not check.ok for check in result.checks)

    def cancel(ts):
        stop.set()
        return "trial", [0., ts]

    assert boards.verify_feedback(control, cancel, stop)[0] is None
    assert boards.verify_feedback(control, None, stop)[0] is None


@pytest.mark.parametrize("failure", ["none", "cancel", "irregular", "host"])
def test_ni_clock_only_approved_after_regular_scans(monkeypatch, nidaq, control, failure):
    stop = Event()
    nidaq.devices[0].ai_samp_modes = ["clocked"]
    paused = []
    monkeypatch.setattr(boards, "_nidaq_control", lambda *a: control)
    monkeypatch.setattr(boards, "_nidaq_stream", lambda *a: boards.StreamCheck(500, 5, 5, measured_hz=500, host_hz=500))

    class TrialIO:
        def __init__(self, ai, count, ao, clock):
            self.clock = clock
            self.hardware = failure != "host"
            self.read_time = 0.
            clock.strategy = "A" if self.hardware else "C"
            clock.fallback = "Continuous AI configuration rejected"

        def read(self):
            self.read_time += .002 if failure != "irregular" else .7
            return [1.]

        def write(self, value):
            if failure == "cancel":
                stop.set()

        def pause(self):
            paused.append(True)

    monkeypatch.setattr(boards, "SingleSampleIO", TrialIO)
    result = boards.benchmark_nidaq("Dev1/ai0", 1, stop, lambda msg: None, check_s=.01)
    if failure == "cancel":
        assert result is None and paused
    elif failure == "none":
        assert result.control.ts == .002 and len(paused) == 2
    else:
        assert result.control.ts is None and "failed" in result.timing
    assert all(not task.started for task in nidaq.tasks)


def test_missing_device_refused_rate_and_cancelled_stream(nidaq, monkeypatch):
    stop = Event()
    with pytest.raises(boards.BenchmarkError, match="not connected"):
        boards.benchmark_nidaq("Dev2/ai0", 1, stop, lambda msg: None)
    monkeypatch.setattr(boards, "configure_ai_continuous", lambda *a, **kw: False)
    result = boards._nidaq_stream(["Dev1/ai0"], .01, .1, stop)
    assert not result.ok and "refused" in result.error
    stop.set()
    assert boards.benchmark_nidaq("Dev1/ai0", 1, stop, lambda msg: None) is None


@pytest.mark.parametrize("fault, message", [
    ("short", "anchors"), ("frequency", "ADC rate"), ("jitter", "jitter"),
    ("ring", "saturated"), ("backlog", "backlog"), ("slow", "delivery"),
])
def test_invalid_stream_timing_diagnostics(monkeypatch, clock, fault, message):
    parser = SimpleNamespace(period=1000, tick_us=1, scans=1, board="UNO", anchors=[],
                             high_water=3 if fault == "ring" else 0)

    def blocks(port, parser, cancelled):
        for i in range(1, 11):
            clock.now += .002 if fault == "slow" else .001
            tick = i * (1200 if fault == "frequency" else 1000)
            if i == 5 and fault == "jitter":
                tick += 20
            parser.anchors.append((i, tick, int(fault == "backlog" and i > 6)))
            parser.frames_received = i
            yield i, [1]
            if fault == "short":
                break

    monkeypatch.setattr(avr, "read_blocks", blocks)
    check = avr.measure(None, parser, .01, Event())
    assert not check.ok and message in check.error


def test_unconfirmed_peak_does_not_turn_into_a_recommendation():
    for margin in (None, lambda: 1):
        assert avr.qualify(lambda slot, full: not full, 1000, 2000, control_margin=margin) == (None, None)


def test_cancelled_arduino_profiles_and_feedback_return_no_result(monkeypatch, control):
    stop = Event()
    stop.set()
    port = SimpleNamespace(tick_us=1.)
    assert not avr.acquisition(port, [0], stop, None, 1.)
    assert avr.feedback(port, [0], 9, control, stop, None, 1.) is None
    monkeypatch.setattr(avr, "read_blocks", lambda *a: [])
    parser = SimpleNamespace(period=1000, tick_us=1., scans=1)
    assert avr.measure(port, parser, .1, stop) is None


def test_feedback_report_distinguishes_peak_from_confirmed_margin(control):
    stream = boards.StreamResult((boards.StreamCheck(100., 10, 9, lost=1),
                                  boards.StreamCheck(50., 5, 3)), None, None)
    adaptive = replace(control, adaptive=True, verified_s=.002)
    result = boards.BenchmarkResult("Board", ("ai0", "ai1"), "ao0", stream, adaptive)
    text = ui.report_text(result)
    assert "Margin unconfirmed" in text and "1 samples lost" in text and "2 samples missing" in text
    text = ui.report_text(replace(result, control=replace(adaptive, recommended_s=.003)))
    assert "Recommended control" in text and "native USB" in text
    assert "First to last ADC" in text and "measured margin" in text


@pytest.mark.parametrize("fail", [False, True])
def test_benchmark_worker_releases_callback_and_emits_once(fail):
    def operation(log):
        log("probing")
        if fail:
            raise OSError("unplugged")
        return "complete"

    worker = ui._BenchmarkThread(operation)
    messages, results = [], []
    worker.progress.connect(messages.append)
    worker.finished_result.connect(results.append)
    worker.run()
    assert messages == ["probing"] and worker._run is None
    assert [str(value) for value in results] == ["unplugged" if fail else "complete"]
