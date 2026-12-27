"""TDD unit tests for pydaq.utils.timing."""

import threading
import time

import pytest

from pydaq.utils import timing
from pydaq.utils.timing import compute_chunk_size, precise_sleep_until


def test_sample_count_includes_exact_endpoints_only():
    assert timing.sample_count(10, 1 / 12345) == 123451
    assert timing.sample_count(0.3, 0.1) == 4
    assert timing.sample_count(0.299999, 0.1) == 3
    assert timing.sample_count(0, 0.1) == 1


def test_compute_chunk_size_scales_with_rate_and_respects_bounds():
    # Low rate -> at least 1 sample
    assert compute_chunk_size(10.0, chunk_s=0.03) == 1
    # 100 Hz @ 30 ms -> 3 samples
    assert compute_chunk_size(100.0, chunk_s=0.03) == 3
    # 10 kHz @ 30 ms -> 300 samples
    assert compute_chunk_size(10000.0, chunk_s=0.03) == 300
    # Respects remaining cap
    assert compute_chunk_size(10000.0, chunk_s=0.03, remaining=50) == 50
    # Rejects invalid rate
    with pytest.raises(ValueError):
        compute_chunk_size(0.0)
    with pytest.raises(ValueError):
        compute_chunk_size(-100.0)


def test_precise_sleep_until_returns_immediately_if_target_in_past():
    now = 10.0
    slept = []

    def fake_clock():
        return now

    def fake_sleep(dt):
        nonlocal now
        slept.append(dt)
        now += dt

    completed = precise_sleep_until(9.5, clock=fake_clock, sleeper=fake_sleep)
    assert completed is True
    assert slept == []


def test_precise_sleep_until_virtual_clock_advances_without_hanging():
    now = 0.0

    def fake_clock():
        return now

    def fake_sleep(dt):
        nonlocal now
        now += dt

    # Works for both large and sub-millisecond intervals under virtual clocks
    assert precise_sleep_until(0.05, clock=fake_clock, sleeper=fake_sleep) is True
    assert now == pytest.approx(0.05)

    assert precise_sleep_until(0.0505, clock=fake_clock, sleeper=fake_sleep) is True
    assert now == pytest.approx(0.0505)


def test_precise_sleep_until_honors_stop_event():
    stop = threading.Event()
    stop.set()

    # Virtual clock with stop already set -> returns False immediately
    now = 0.0
    completed = precise_sleep_until(
        1.0, stop_event=stop, clock=lambda: now, sleeper=lambda dt: None
    )
    assert completed is False

    # Real clock with stop set from another thread -> wakes up promptly
    stop2 = threading.Event()
    t0 = time.perf_counter()

    def trigger():
        time.sleep(0.015)
        stop2.set()

    th = threading.Thread(target=trigger)
    th.start()
    completed2 = precise_sleep_until(t0 + 2.0, stop_event=stop2)
    th.join(timeout=1.0)
    elapsed = time.perf_counter() - t0
    assert completed2 is False
    assert elapsed < 0.2


def test_precise_sleep_until_real_clock_accuracy():
    target = time.perf_counter() + 0.015
    completed = precise_sleep_until(target)
    end = time.perf_counter()
    assert completed is True
    assert end >= target
    # Should not overshoot wildly
    assert (end - target) < 0.05


@pytest.mark.skipif(
    timing._SLEEP_ERROR_S > 0, reason="this sleep is coarse, so the wait ends in a polite loop"
)
@pytest.mark.parametrize("period", [0.001, 0.002, 0.01])
def test_short_waits_leave_the_processor_to_the_window(period):
    """Busy-waiting held the interpreter and froze the window with Ts <= 2 ms."""
    stop = threading.Event()
    cpu, start = time.thread_time(), time.perf_counter()
    for k in range(1, 1 + int(0.2 / period)):
        precise_sleep_until(start + k * period, stop_event=stop)
    assert time.thread_time() - cpu < 0.5 * (time.perf_counter() - start)


@pytest.mark.parametrize("seconds", [0.005, 0.01, 0.02, 0.1])
def test_coarse_event_wait_does_not_delay_the_sample(seconds):
    """On Windows, Event.wait only wakes up on ticks of about 16 ms."""

    class CoarseEvent(threading.Event):
        def wait(self, timeout=None):
            return super().wait(timeout + 0.02)

    target = time.perf_counter() + seconds
    assert precise_sleep_until(target, stop_event=CoarseEvent()) is True
    assert 0 <= time.perf_counter() - target < 0.01


def test_coarse_sleep_does_not_delay_the_sample(monkeypatch):
    """Python 3.10 on Windows: time.sleep is as coarse as Event.wait."""

    # A virtual clock keeps the check exact on every platform. A real sleep is already
    # coarse on Windows before 3.11, so adding the error on top of it counted it twice.
    now = 0.0
    yields = []

    def clock():
        return now

    def coarse_sleep(seconds):
        nonlocal now
        if seconds:
            now += seconds + 0.015
        else:
            yields.append(1)
            now += 1e-5

    monkeypatch.setattr(timing, "_REAL_PERF_COUNTER", clock)
    monkeypatch.setattr(timing, "_REAL_SLEEP", coarse_sleep)
    monkeypatch.setattr(timing, "_SLEEP_ERROR_S", 0.016)
    assert precise_sleep_until(0.025, clock=clock, sleeper=coarse_sleep) is True
    assert 0 <= now - 0.025 < 0.01
    assert yields  # the remainder is a polite loop, not a sleep that overshoots

    yields.clear()
    start = now
    assert precise_sleep_until(start + 0.002, clock=clock, sleeper=coarse_sleep) is True
    assert yields  # the window gets its turn even when the period is too short to sleep
    assert 0 <= now - (start + 0.002) < 0.01
