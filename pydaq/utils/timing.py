"""Pure-Python high-precision timing and chunk sizing utilities.

This module intentionally has zero Qt or pyqtgraph imports so ``pydaq.utils``
remains lightweight and importable in headless environments.
"""

from __future__ import annotations

import math
import sys
import threading
import time
from collections.abc import Callable

_REAL_PERF_COUNTER = time.perf_counter
_REAL_SLEEP = time.sleep

# Event.wait may be late by about 16 ms on Windows, so it stops this long before the target.
_EVENT_MARGIN_S = 0.03
# time.sleep is just as coarse on Windows before Python 3.11.
_SLEEP_ERROR_S = 0.016 if sys.platform == "win32" and sys.version_info < (3, 11) else 0.0


def sample_count(duration: float, period: float) -> int:
    """Include time zero and an endpoint rounded down by one floating-point step."""
    return math.floor(math.nextafter(duration / period, math.inf)) + 1


def compute_chunk_size(
    fs: float,
    chunk_s: float = 0.03,
    remaining: int | None = None,
) -> int:
    """Compute a chunk size (samples/channel) targeting ~``chunk_s`` latency.

    Always returns at least 1 (or ``remaining`` if smaller and positive).
    """
    if fs <= 0:
        raise ValueError(f"[PYDAQ] Sampling rate fs must be > 0, got {fs!r}.")
    if chunk_s <= 0:
        raise ValueError(f"[PYDAQ] chunk_s must be > 0, got {chunk_s!r}.")

    chunk = max(1, int(round(fs * chunk_s)))
    if remaining is not None:
        return max(1, min(chunk, int(remaining)))
    return chunk


def precise_sleep_until(
    target_time: float,
    *,
    stop_event: threading.Event | None = None,
    clock: Callable[[], float] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> bool:
    """Sleep until ``target_time`` without holding the interpreter.

    Returns ``True`` if ``target_time`` was reached, or ``False`` if cancelled
    early via ``stop_event``.

    The wait never spins: a busy loop keeps the GIL and freezes the window when
    the sampling period is short. A patched clock or sleeper (for example, a
    virtual test clock whose time only advances inside ``sleep``) gets a single
    call to ``sleeper``.
    """
    clk = time.perf_counter if clock is None else clock
    slp = time.sleep if sleeper is None else sleeper

    if stop_event is not None and stop_event.is_set():
        return False

    remaining = target_time - clk()
    if remaining <= 0.0:
        return True

    if clk is _REAL_PERF_COUNTER and slp is _REAL_SLEEP:
        if stop_event is not None and remaining > _EVENT_MARGIN_S:
            if stop_event.wait(remaining - _EVENT_MARGIN_S):
                return False
        remaining = target_time - clk() - _SLEEP_ERROR_S
        if remaining > 0.0:
            slp(remaining)
        while clk() < target_time:
            slp(0)  # gives the GIL away
    else:
        slp(remaining)

    return not (stop_event is not None and stop_event.is_set())
