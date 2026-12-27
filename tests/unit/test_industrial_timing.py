"""Unit tests for IndustrialTiming diagnostics and timing.json integration."""

from __future__ import annotations

import json
import math

import numpy as np

from pydaq.backends import DeviceCapabilities, IndustrialTiming, QualityCode, SampleReading
from pydaq.utils.base import save_timing_json


def test_industrial_timing_detects_fieldbus_macrocycle_and_stale_samples(tmp_path):
    timing = IndustrialTiming(
        protocol="opcua",
        endpoint="opc.tcp://127.0.0.1:4840/plant",
        requested_s=0.1,
        channels=["LIT_101"],
        stale_warning_ratio=0.25,
    )
    # Simulate Fieldbus updating every 0.5 s while host polls every 0.1 s (80% stale)
    host_times = np.arange(10, dtype=float) * 0.1
    source_times = [0.0, 0.0, 0.0, 0.0, 0.0, 0.5, 0.5, 0.5, 0.5, 0.5]
    for ht, st in zip(host_times, source_times):
        timing.record_reading(
            SampleReading(
                values={"LIT_101": 25.0},
                host_time_s=ht,
                source_times_s={"LIT_101": st},
                qualities={"LIT_101": QualityCode.GOOD},
                rtt_s=0.008,
            )
        )

    assert timing.source_timestamps_available is True
    assert timing.stale_samples == 8
    assert math.isclose(timing.stale_ratio, 8 / 9)
    assert math.isclose(timing.estimated_source_period_s or 0.0, 0.5)
    issue = timing.analysis_issue()
    assert issue is not None and "repeated timestamps" in issue

    summary = timing.to_timing_summary(host_times, expected=10)
    assert summary["regular"] is False
    assert summary["industrial"]["protocol"] == "opcua"
    assert summary["industrial"]["rtt_ms"]["p50"] == 8.0

    saved = save_timing_json(tmp_path, summary)
    loaded = json.loads(saved.read_text(encoding="utf-8"))
    assert loaded["industrial"]["stale_samples"] == 8


def test_industrial_timing_clean_session_and_error_reporting():
    timing = IndustrialTiming("modbus_tcp", "127.0.0.1:502", 0.1, ["PV"])
    assert timing.rtt_summary_ms() == {}
    assert timing.stale_ratio == 0.0
    assert timing.estimated_source_period_s is None
    assert timing.analysis_issue() is None

    for i in range(4):
        timing.record_reading(
            SampleReading(values={"PV": float(i)}, host_time_s=i * 0.1, rtt_s=0.005)
        )
    assert timing.analysis_issue() is None

    timing.host_overruns = 1
    assert "overruns" in (timing.analysis_issue() or "") or "deadline" in (
        timing.analysis_issue() or ""
    )

    timing.quality_counts[QualityCode.BAD.value] = 1
    assert "BAD" in (timing.analysis_issue() or "")

    timing.error = "connection lost"
    assert timing.analysis_issue() == "connection lost"
    summary = timing.to_timing_summary([0.0, 0.1, 0.2, 0.3], expected=4)
    assert summary["industrial"]["error"] == "connection lost"

    caps = DeviceCapabilities(protocol="opcua", endpoint="opc.tcp://localhost:4840")
    assert caps.engineering_units_native is True
