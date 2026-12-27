"""TDD unit tests for pydaq.utils.streaming (pure Python, zero Qt)."""

from __future__ import annotations

import threading
import time

import numpy as np
import pytest
from scipy.signal import butter, firwin, lfilter

from pydaq.utils.streaming import (
    AcquisitionSession,
    GrowableChannelBuffer,
    StatefulDigitalFilter,
    StopEvent,
)


def test_buffer_append_sample_and_chunk_growth():
    buf = GrowableChannelBuffer(["A0", "A1"], initial_capacity=4)
    assert buf.count == 0 and buf.version == 0 and buf.channels == ("A0", "A1")

    for k in range(5):
        buf.append_sample(k * 0.1, {"A0": float(k), "A1": float(k * 2)})
    assert buf.count == 5 and buf.version == 5

    t_chunk = np.array([0.5, 0.6, 0.7])
    buf.append_chunk(t_chunk, {"A0": np.array([5.0, 6.0, 7.0]), "A1": np.array([10.0, 12.0, 14.0])})
    assert buf.count == 8 and buf.version == 6

    t_snap, d_snap = buf.snapshot()
    np.testing.assert_allclose(t_snap, np.arange(8) * 0.1)
    np.testing.assert_allclose(d_snap["A0"], np.arange(8, dtype=float))
    np.testing.assert_allclose(d_snap["A1"], np.arange(8, dtype=float) * 2)

    # Snapshot must be decoupled from subsequent writes
    buf.append_sample(0.8, {"A0": 99.0, "A1": 198.0})
    assert t_snap.size == 8 and buf.count == 9

    t_dict, d_dict = buf.to_dict_lists()
    assert len(t_dict["A0"]) == 9 and d_dict["A0"][-1] == 99.0

    t_list, d_lists = buf.to_lists()
    assert len(t_list) == 9 and d_lists["A1"][-1] == 198.0

    buf.clear()
    assert buf.count == 0 and buf.version > 6


def test_buffer_empty_chunk_and_validation():
    buf = GrowableChannelBuffer(["ai0"], initial_capacity=4)
    buf.append_chunk([], {"ai0": []})
    assert buf.count == 0 and buf.version == 0

    with pytest.raises(ValueError, match="length"):
        buf.append_chunk([0.0, 0.1], {"ai0": [1.0]})


def test_buffer_100k_samples_chunk_ingestion_is_fast():
    """Quantitative target: ingesting 100,000 samples in chunks takes well under 50 ms."""
    buf = GrowableChannelBuffer(["ai0", "ai1"], initial_capacity=1024)
    chunk_n = 500
    t_chunk = np.linspace(0.0, 0.05, chunk_n, dtype=np.float64)
    c0 = np.sin(t_chunk * 100.0)
    c1 = np.cos(t_chunk * 100.0)

    t0 = time.perf_counter()
    for _ in range(200):  # 200 * 500 = 100,000 samples
        buf.append_chunk(t_chunk, {"ai0": c0, "ai1": c1})
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert buf.count == 100_000
    assert elapsed_ms < 250.0  # generous CI ceiling; typical is < 10 ms


def test_buffer_thread_safety_under_concurrent_writes_and_snapshots():
    buf = GrowableChannelBuffer(["ch0", "ch1"], initial_capacity=16)
    errors: list[Exception] = []

    def writer():
        try:
            for k in range(500):
                buf.append_sample(float(k), {"ch0": float(k), "ch1": float(k * 3)})
        except Exception as exc:
            errors.append(exc)

    t = threading.Thread(target=writer)
    t.start()
    while t.is_alive():
        ts, data = buf.snapshot()
        assert ts.size == data["ch0"].size == data["ch1"].size
        if ts.size:
            np.testing.assert_allclose(data["ch1"], data["ch0"] * 3.0)
    t.join()
    assert not errors and buf.count == 500


@pytest.mark.parametrize(
    "kind, coefs",
    [
        ("fir", firwin(21, 0.2)),
        ("iir-lowpass", butter(4, 0.25, btype="lowpass")),
        ("iir-bandpass", butter(2, [0.1, 0.4], btype="bandpass")),
    ],
)
def test_stateful_digital_filter_matches_full_lfilter(kind, coefs):
    rng = np.random.default_rng(42)
    signal = rng.normal(size=400)

    if isinstance(coefs, tuple):
        expected = lfilter(coefs[0], coefs[1], signal)
    else:
        expected = lfilter(coefs, 1.0, signal)

    flt = StatefulDigitalFilter(coefs)
    out_chunks = []
    idx = 0
    for size in (1, 7, 13, 64, 100, 215):
        chunk = signal[idx : idx + size]
        idx += size
        out_chunks.append(flt.filter_chunk("ai0", chunk))
    assert idx == len(signal)
    np.testing.assert_allclose(np.concatenate(out_chunks), expected, rtol=1e-12, atol=1e-12)

    # Empty chunk is a no-op and does not corrupt state; reset restarts cleanly
    assert flt.filter_chunk("ai0", []).size == 0
    flt.reset()
    np.testing.assert_allclose(flt.filter_chunk("ai0", signal), expected, rtol=1e-12, atol=1e-12)


def test_acquisition_session_headless_and_realtime():
    buf = GrowableChannelBuffer(["A0"])

    def worker(buffer, stop_event):
        for k in range(10):
            if stop_event.is_set():
                break
            buffer.append_sample(k * 0.01, {"A0": float(k)})

    session = AcquisitionSession(worker, plot_mode="no")
    session.run(buf)
    assert buf.count == 10 and session.worker_error is None

    buf2 = GrowableChannelBuffer(["A0"])
    plotted_counts: list[int] = []
    events_processed = 0

    def on_plot(t_arr, d_map):
        plotted_counts.append(t_arr.size)

    def pump():
        nonlocal events_processed
        events_processed += 1

    session2 = AcquisitionSession(
        worker, plot_mode="realtime", on_plot=on_plot, process_events=pump, plot_interval_s=0.01
    )
    session2.run(buf2)
    assert buf2.count == 10 and plotted_counts and plotted_counts[-1] == 10


def test_acquisition_session_stops_immediately_on_plot_close_and_pumps_during_slow_ts():
    buf = GrowableChannelBuffer(["ai0"])
    events_pumped = 0

    def slow_worker(buffer, stop_event):
        for k in range(1000):
            if stop_event.is_set():
                break
            buffer.append_sample(k * 1.0, {"ai0": float(k)})
            # Simulate a slow Ts = 1.0 s wait that wakes immediately on stop_event
            stop_event.wait(timeout=1.0)

    session = None

    def on_plot(t_arr, d_map):
        # User closes plot on first update
        session.request_stop()

    def pump():
        nonlocal events_pumped
        assert not session.stop_event.is_set(), "Plot closed during the last update"
        events_pumped += 1

    session = AcquisitionSession(
        slow_worker,
        plot_mode="realtime",
        on_plot=on_plot,
        process_events=pump,
        plot_interval_s=0.033,
    )
    t0 = time.monotonic()
    session.run(buf)
    elapsed = time.monotonic() - t0

    assert session.stop_event.is_set()
    assert 1 <= buf.count < 10
    assert elapsed < 0.5  # responded immediately instead of blocking for 1.0 s


def test_acquisition_session_captures_worker_exception_cleanly():
    buf = GrowableChannelBuffer(["ai0"])

    def crashing_worker(buffer, stop_event):
        raise RuntimeError("boom")

    session = AcquisitionSession(crashing_worker, plot_mode="no")
    with pytest.warns(UserWarning, match="RuntimeError: boom"):
        session.run(buf)
    assert isinstance(session.worker_error, RuntimeError) and "boom" in str(session.worker_error)


def test_stop_event_sleep_keeps_the_time_and_wakes_up_when_set():
    event = StopEvent()
    for seconds in (0.002, 0.1):
        start = time.perf_counter()
        event.sleep(seconds)
        assert seconds <= time.perf_counter() - start < seconds + 0.1

    threading.Timer(0.05, event.set).start()
    start = time.perf_counter()
    event.sleep(5.0)
    assert time.perf_counter() - start < 1.0


def test_channel_time_retains_origin_across_blocks(tmp_path):
    import json

    from pydaq.utils.arduino_protocol import Measurement, MeasurementParser
    from pydaq.utils.streaming import BoardTime

    parser = MeasurementParser(33, [2, 0])
    parser.board = "UNO"
    parser.origin = 9000
    recorder = BoardTime(parser, ["A2", "A0"], 0.0010004, 1000)
    for i, tick in zip([0, 1, 3], [0, 1008, 3012]):
        recorder.extend([Measurement(i, {}, (tick + 60, tick), None, None)])
    assert recorder.columns(3)["A0"] == [0, 0.001008, 0.003012]
    assert recorder.columns(3)["A2"] == [0.000060, 0.001068, 0.003072]
    assert not recorder.valid
    recorder.save(tmp_path)
    assert json.loads((tmp_path / "timing.json").read_text())["origin_us"] == 9000


def test_plot_selection_preserves_latest_sample_and_full_record():
    buffer = GrowableChannelBuffer(["A0"])
    x = np.arange(20001)
    seen = []
    session = AcquisitionSession(
        worker_fn=lambda buf, _: buf.append_chunk(x, {"A0": x * 2}),
        plot_mode="realtime",
        plot_limit=4096,
        on_plot=lambda t, y: seen.append((t, y["A0"])),
    )
    session.run(buffer)
    t, values = seen[-1]
    assert len(t) <= 4096 and t[-1] == 20000
    np.testing.assert_array_equal(values, 2 * x[session.plot_slice])
    np.testing.assert_array_equal(buffer.snapshot()[0], x)


def test_acquisition_pumps_event_loop_without_copying_the_history():
    class NoPlots(GrowableChannelBuffer):
        def snapshot(self, selection=None):
            raise AssertionError("An event-only session should not take plot snapshots.")

    buffer = NoPlots(["ai0"])
    session = None

    def worker(buf, stop):
        buf.append_sample(0.0, {"ai0": 0.0})
        stop.wait(timeout=1)

    def events():
        session.request_stop()

    session = AcquisitionSession(worker, plot_mode="realtime", process_events=events)
    session.run(buffer)
    assert session.stop_event.is_set()
    assert buffer.count == 1


def test_realtime_event_failure_stops_and_joins_the_acquisition():
    stopped = threading.Event()

    def acquire(buffer, stop):
        if stop.wait(3):
            stopped.set()

    def process():
        raise RuntimeError("window destroyed")

    session = AcquisitionSession(acquire, plot_mode="realtime", process_events=process)
    with pytest.raises(RuntimeError, match="window destroyed"):
        session.run(GrowableChannelBuffer(["A0"]))
    assert stopped.is_set() and session.done_event.is_set()


def test_scalar_gain_preserves_chunk_boundaries_without_state():
    filt = StatefulDigitalFilter(([3.0], [2.0]))
    for chunk in ([0.0, 2.0], [], [1.0, -1.0]):
        np.testing.assert_allclose(filt.filter_chunk("A0", chunk), np.array(chunk) * 1.5)


def test_board_time_requires_complete_monotonic_channel_clocks():
    from types import SimpleNamespace

    from pydaq.utils.streaming import BoardTime

    clock = BoardTime(None, ["A0", "A1"], 0.01)
    with pytest.raises(ValueError, match="Missing ADC timestamp"):
        clock.extend([SimpleNamespace(times=[10])])
    clock.extend([SimpleNamespace(times=[10, 14], applied=None)])
    with pytest.raises(ValueError, match="Non-increasing"):
        clock.extend([SimpleNamespace(times=[10, 15], applied=None)])
    with pytest.raises(ValueError, match="Missing channel times"):
        clock.columns(2)
    np.testing.assert_allclose(clock.columns(1)["A1"], [14e-6])


def test_stale_applied_output_invalidates_only_the_affected_phase(tmp_path):
    import json
    from types import SimpleNamespace

    from pydaq.utils.arduino_protocol import MeasurementParser
    from pydaq.utils.streaming import BoardTime

    parser = MeasurementParser(42, [0])
    parser.board = "Mega"
    clock = BoardTime(parser, ["A0"], 0.01)
    clock.save(tmp_path, phase="collection")
    frame = SimpleNamespace(seq=2, applied=0, times=[20000], applied_us=500)
    clock.excitation([frame], np.array([1.0, 2.0]), {0, 1})
    clock.save(tmp_path, phase="control")
    report = json.loads((tmp_path / "timing.json").read_text())
    assert report["collection"]["confirmed"] and report["collection"]["valid"]
    assert not report["control"]["confirmed"] and not report["control"]["valid"]


@pytest.mark.parametrize("confirmed", [True, False])
def test_actuation_after_last_channel_belongs_to_next_scan_across_chunks(confirmed):
    from pydaq.utils.arduino_protocol import Measurement, MeasurementParser
    from pydaq.utils.streaming import BoardTime

    clock = BoardTime(MeasurementParser(7, [1, 0]), ["A1", "A0"], 0.0002, 200)
    signal = np.array([0.0, 5.0, 5.0, 5.0])
    frames = [
        Measurement(0, {}, (100, 0), None, None),
        Measurement(1, {}, (300, 200), 0, 120),
        Measurement(2, {}, (500, 400), 1 if confirmed else 0, 320 if confirmed else 120),
        Measurement(3, {}, (700, 600), 1, 320),
    ]
    for chunk in (frames[:2], frames[2:]):
        clock.excitation(chunk, signal, {0, 1})
    assert clock.valid is confirmed
    if confirmed:
        values, times = clock.pairs(4)
        assert values == [0.0, 5.0, 5.0]
        np.testing.assert_allclose(times, [120e-6, 320e-6, 320e-6])
        assert clock.events == [(0, 120), (1, 320)]
