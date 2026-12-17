"""Pure-Python high-precision timing and chunk sizing utilities.

This module intentionally has zero Qt or pyqtgraph imports so ``pydaq.utils``
remains lightweight and importable in headless environments.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

_REAL_PERF_COUNTER = time.perf_counter
_REAL_SLEEP = time.sleep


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
    spin_threshold: float = 0.002,
    stop_event: threading.Event | None = None,
    clock: Callable[[], float] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> bool:
    """Sleep until ``target_time`` using coarse OS sleep + short spin-wait.

    Returns ``True`` if ``target_time`` was reached, or ``False`` if cancelled
    early via ``stop_event``.

    When ``time.perf_counter`` or ``time.sleep`` is patched (for example, by a
    virtual test clock whose time only advances inside ``sleep``), this helper
    automatically avoids busy-spinning and delegates directly to ``sleeper``.
    """
    clk = time.perf_counter if clock is None else clock
    slp = time.sleep if sleeper is None else sleeper

    if stop_event is not None and stop_event.is_set():
        return False

    remaining = target_time - clk()
    if remaining <= 0.0:
        return True

    use_spin = (
        spin_threshold > 0.0
        and clk is _REAL_PERF_COUNTER
        and slp is _REAL_SLEEP
    )

    if not use_spin:
        # Virtual clock or zero spin threshold: advance cleanly without busy-wait.
        slp(remaining)
        return not (stop_event is not None and stop_event.is_set())

    # Real wall-clock hybrid pacing: coarse sleep first, then short spin.
    while True:
        if stop_event is not None and stop_event.is_set():
            return False
        remaining = target_time - clk()
        if remaining <= spin_threshold:
            break
        coarse = remaining - spin_threshold
        if stop_event is not None:
            if stop_event.wait(min(coarse, 0.02)):
                return False
        else:
            slp(coarse)

    while clk() < target_time:
        if stop_event is not None and stop_event.is_set():
            return False

    return True
