"""Reproducible device timing limits, independent of the test host's speed."""

from dataclasses import replace
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

from pydaq.guis import benchmarking_widget as ui
from pydaq.utils import arduino_benchmark as avr
from pydaq.utils import benchmark_boards as boards
from pydaq.utils.benchmark import ControlResult, PeriodCheck, summarize_round_trip


@pytest.fixture
def control():
    latencies = np.array([0.0009, 0.001])
    check = PeriodCheck(
        0.002, 16, 0.0, 0.0, measured_hz=500.0, action_us=17.0, compute_us=22.0, ack_us=700.0
    )
    return ControlResult(summarize_round_trip(latencies), (check,))


def test_cancel_and_invalid_feedback_never_confirm_a_period(control):
    stop = Event()
    empty = replace(control, checks=())
    assert boards.verify_feedback(empty, None, stop) == (empty, "Host limit not reached")
    for timestamps in ([0.0], [0.0, 0.6]):
        result, _ = boards.verify_feedback(control, lambda ts, t=timestamps: ("trial", t), stop)
        assert result.ts is None and all(not check.ok for check in result.checks)

    def cancel(ts):
        stop.set()
        return "trial", [0.0, ts]

    assert boards.verify_feedback(control, cancel, stop)[0] is None
    assert boards.verify_feedback(control, None, stop)[0] is None


@pytest.mark.parametrize("failure", ["none", "cancel", "irregular", "host"])
def test_ni_clock_only_approved_after_regular_scans(monkeypatch, nidaq, control, failure):
    stop = Event()
    nidaq.devices[0].ai_samp_modes = ["clocked"]
    paused = []
    monkeypatch.setattr(boards, "_nidaq_control", lambda *a: control)
    monkeypatch.setattr(
        boards,
        "_nidaq_stream",
        lambda *a: boards.StreamCheck(500, 5, 5, measured_hz=500, host_hz=500),
    )

    class TrialIO:
        def __init__(self, ai, count, ao, clock):
            self.clock = clock
            self.hardware = failure != "host"
            self.read_time = 0.0
            clock.strategy = "A" if self.hardware else "C"
            clock.fallback = "Continuous AI configuration rejected"

        def read(self):
            self.read_time += 0.002 if failure != "irregular" else 0.7
            return [1.0]

        def write(self, value):
            if failure == "cancel":
                stop.set()

        def pause(self):
            paused.append(True)

    monkeypatch.setattr(boards, "SingleSampleIO", TrialIO)
    result = boards.benchmark_nidaq("Dev1/ai0", 1, stop, lambda msg: None, check_s=0.01)
    if failure == "cancel":
        assert result is None and paused
    elif failure == "none":
        assert result.control.ts == 0.002 and len(paused) == 2
    else:
        assert result.control.ts is None and "failed" in result.timing
    assert all(not task.started for task in nidaq.tasks)


def test_missing_device_refused_rate_and_cancelled_stream(nidaq, monkeypatch):
    stop = Event()
    with pytest.raises(boards.BenchmarkError, match="not connected"):
        boards.benchmark_nidaq("Dev2/ai0", 1, stop, lambda msg: None)
    monkeypatch.setattr(boards, "configure_ai_continuous", lambda *a, **kw: False)
    result = boards._nidaq_stream(["Dev1/ai0"], 0.01, 0.1, stop)
    assert not result.ok and "refused" in result.error
    stop.set()
    assert boards.benchmark_nidaq("Dev1/ai0", 1, stop, lambda msg: None) is None


@pytest.mark.parametrize(
    "fault, message",
    [
        ("short", "anchors"),
        ("frequency", "ADC rate"),
        ("jitter", "jitter"),
        ("ring", "saturated"),
        ("backlog", "backlog"),
        ("slow", "delivery"),
    ],
)
def test_invalid_stream_timing_diagnostics(monkeypatch, clock, fault, message):
    parser = SimpleNamespace(
        period=1000,
        tick_us=1,
        scans=1,
        board="UNO",
        anchors=[],
        high_water=3 if fault == "ring" else 0,
    )

    def blocks(port, parser, cancelled):
        for i in range(1, 11):
            clock.now += 0.002 if fault == "slow" else 0.001
            tick = i * (1200 if fault == "frequency" else 1000)
            if i == 5 and fault == "jitter":
                tick += 20
            parser.anchors.append((i, tick, int(fault == "backlog" and i > 6)))
            parser.frames_received = i
            yield i, [1]
            if fault == "short":
                break

    monkeypatch.setattr(avr, "read_blocks", blocks)
    check = avr.measure(None, parser, 0.01, Event())
    assert not check.ok and message in check.error


def test_unconfirmed_peak_does_not_turn_into_a_recommendation():
    for margin in (None, lambda: 1):
        assert avr.qualify(lambda slot, full: not full, 1000, 2000, control_margin=margin) == (
            None,
            None,
        )


def test_cancelled_arduino_profiles_and_feedback_return_no_result(monkeypatch, control):
    stop = Event()
    stop.set()
    port = SimpleNamespace(tick_us=1.0)
    assert not avr.acquisition(port, [0], stop, None, 1.0)
    assert avr.feedback(port, [0], 9, control, stop, None, 1.0) is None
    monkeypatch.setattr(avr, "read_blocks", lambda *a: [])
    parser = SimpleNamespace(period=1000, tick_us=1.0, scans=1)
    assert avr.measure(port, parser, 0.1, stop) is None


def test_feedback_report_distinguishes_peak_from_confirmed_margin(control):
    stream = boards.StreamResult(
        (boards.StreamCheck(100.0, 10, 9, lost=1), boards.StreamCheck(50.0, 5, 3)), None, None
    )
    adaptive = replace(control, adaptive=True, verified_s=0.002)
    result = boards.BenchmarkResult("Board", ("ai0", "ai1"), "ao0", stream, adaptive)
    text = ui.report_text(result)
    assert "Margin unconfirmed" in text and "1 samples lost" in text and "2 samples missing" in text
    text = ui.report_text(replace(result, control=replace(adaptive, recommended_s=0.003)))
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


@pytest.mark.parametrize(
    "stage", ["firmware", "legacy", "profiles", "control", "feedback", "scheduled"]
)
def test_arduino_interrupted_benchmark_closes_port_without_publishing_limits(
    arduino, control, monkeypatch, stage
):
    stop = Event()
    stream = boards.StreamResult((), 0.001, "verified")
    arduino.pydaq4 = stage in {"profiles", "feedback"}

    def verify(port):
        if stage == "firmware":
            stop.set()
        return True

    def negotiate(port, channels, **kwargs):
        if stage == "legacy":
            raise RuntimeError("outdated timer")
        return SimpleNamespace(board="UNO", size=16)

    monkeypatch.setattr(boards, "verify_firmware_v2", verify)
    monkeypatch.setattr(boards, "negotiate_timing", negotiate)
    monkeypatch.setattr(boards, "_stream_ladder", lambda *a, **kw: stream)
    monkeypatch.setattr(
        boards, "benchmark_control", lambda *a: None if stage == "control" else control
    )
    monkeypatch.setattr(avr, "compare_clocks", lambda *a: ())
    monkeypatch.setattr(
        avr,
        "acquisition",
        lambda *a: () if stage == "profiles" else (SimpleNamespace(stream=stream),),
    )
    monkeypatch.setattr(avr, "feedback", lambda *a: None)
    monkeypatch.setattr("pydaq.utils.arduino_schedule.supported", lambda *a: True)
    monkeypatch.setattr(boards, "verify_feedback", lambda *a: (None, "cancelled"))
    if stage == "legacy":
        with pytest.raises(boards.FirmwareRequired, match="outdated timer"):
            boards.benchmark_arduino("COM1", 1, stop, lambda msg: None)
    else:
        assert boards.benchmark_arduino("COM1", 1, stop, lambda msg: None) is None
    assert not arduino.is_open and arduino.sent[-1] == "0"


def test_adc_clock_comparison_retries_failed_link_and_reports_clipping(monkeypatch):
    port = SimpleNamespace(link_ceiling=2_000_000)
    attempts = []
    stops = []

    def begin(port, session, channels, period, profile, baud, *, divider, vref):
        attempts.append((baud, divider))
        if baud == 2_000_000:
            raise TimeoutError("link saturated")
        return SimpleNamespace(order=channels, frames_received=128)

    monkeypatch.setattr(avr, "verify_stream_link", lambda *a: None)
    monkeypatch.setattr(avr, "negotiate_timing", lambda *a: object())
    monkeypatch.setattr(avr, "negotiate_link", lambda port, session: port.link_ceiling)
    monkeypatch.setattr(avr, "begin_blocks", begin)
    monkeypatch.setattr(
        avr, "read_blocks", lambda *a: [(0.0, np.tile([[0], [1023], [512], [512]], (32, 1)))]
    )
    monkeypatch.setattr(avr, "stop_trial", stops.append)
    rows = avr.compare_clocks(port, [0], Event())
    assert attempts[:2] == [(2_000_000, 7), (1_000_000, 7)]
    assert len(stops) == len(attempts) == 5
    assert [r.khz for r in rows] == [125, 250, 500, 1000]
    assert all(r.rails == 0.5 for r in rows)


@pytest.mark.parametrize(
    "failure,reason",
    [
        ("timeout", "Board rate"),
        ("queue", "output queue"),
        ("jitter", "Irregular sampling"),
    ],
)
def test_stream_integrity_checks_even_when_average_rate_is_correct(
    monkeypatch, arduino, clock, failure, reason
):
    from unittest.mock import Mock

    ticks = [0, 1300 if failure == "jitter" else 1000, 2000]
    frames = [SimpleNamespace(times=[t]) for t in ticks]
    parser = SimpleNamespace(
        size=16,
        feed=lambda raw: frames,
        rejected=0,
        overflow=failure == "queue",
        late_outputs=0,
        dropped_frames=0,
        checksum_errors=0,
    )
    monkeypatch.setattr(boards, "negotiate_timing", lambda *a, **kw: parser)
    monkeypatch.setattr(
        arduino, "read", Mock(return_value=b"" if failure == "timeout" else b"frames")
    )
    result = boards._arduino_stream(arduino, [0], 0.001, 0.003, Event())
    assert not result.ok and reason in result.error
    if failure != "timeout":
        assert result.measured_hz == 1000.0


def test_benchmark_report_separates_per_input_rate_and_late_cycles(control):
    stream = boards.StreamResult((), 0.001, "verified")
    profiles = (avr.Profile("precision", None, stream, 800.0, 0.1),)
    failed = PeriodCheck(0.001, 10, 0.2, 0.001)
    checks = replace(control, checks=(failed, *control.checks))
    result = boards.BenchmarkResult("Board", ("A0", "A1"), "D9", stream, checks, profiles=profiles)
    report = ui.report_text(result)
    assert "native USB" in report and "20.0% late" in report
    assert "per channel" in report and "Total for 2 inputs" in report
    assert ui.format_rate(800.0) in report and ui.format_rate(1600.0) in report
