"""TDD unit tests for pydaq.utils.timing."""

import threading
import time

import pytest

from pydaq.utils.timing import compute_chunk_size, precise_sleep_until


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
    completed = precise_sleep_until(target, spin_threshold=0.002)
    end = time.perf_counter()
    assert completed is True
    assert end >= target
    # Should not overshoot wildly
    assert (end - target) < 0.05
