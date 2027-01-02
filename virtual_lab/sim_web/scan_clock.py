"""Declared virtual conversion times, never measurements of a physical ADC."""

import numpy as np

from pydaq.utils.arduino_blocks import adc_scan_floor, scan_period
from pydaq.utils.arduino_protocol import min_stream_period_us


def channel_clock(times, channels, board, ts, *, outputs=(), pwm=False):
    """Map scan starts to channel timestamps in the native multiplexer order."""
    spacing, period = 0., ts
    model = "virtual-scan-clock"
    note = "No measured NI conversion rate; channels share the simulated scan timestamp."
    order = list(channels)
    if board.family == "arduino":
        order = sorted(channels, key=lambda c: int(c.upper().lstrip("A")))
        width = len(order)
        mega = board.port == "COM3"
        timer_pins = {"D11","D12"} if mega else {"D9","D10"}
        period_us = round(ts * 1e6)
        board.validate_period(ts,width)
        fast = (period_us <= 10000 and len(outputs) <= 12 and
                not (pwm and timer_pins.intersection(p.split()[0] for p in outputs))) if outputs else (
                    width == 1 or period_us < min_stream_period_us(width, board="MEGA2560" if mega else "UNO"))
        legacy = board.check_firmware().get("version") == "PYDAQ3"
        if legacy and board.adc_profile == "performance":
            raise ValueError("Upload PYDAQ4 firmware to enable the performance ADC profile.")
        ticks = scan_period(period_us,width, profile=board.adc_profile) if fast and not legacy else None
        if ticks is not None:
            model, spacing, period = "virtual-timer-slots", ticks / width, ticks / 1e6
            note = "Equal-slot PYDAQ4 timer scan; nominal board tick is one microsecond."
        elif legacy:
            model, spacing = "virtual-legacy-fixture", 60.
            note = "The virtual PYDAQ3 fixture models 60 us conversion spacing; not a hardware measurement."
        else:
            model, spacing = "virtual-sequential-adc", float(adc_scan_floor(board.adc_profile,1))
            note = "Sequential ADC conversion spacing is modeled from the selected profile, not measured."
    info = dict(clock_model=model, clock_assumption=note, channel_spacing_us=spacing,
                programmed_period_s=period)
    base = np.asarray(times, dtype=float) * (period / ts)
    return {ch:(base + order.index(ch)*spacing/1e6).tolist() for ch in channels}, info
