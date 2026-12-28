"""Core ``DeviceBackend`` protocol and ``IndustrialTiming`` diagnostics."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol, runtime_checkable

import numpy as np

from pydaq.backends.types import DeviceCapabilities, QualityCode, SampleReading, TagSpec
from pydaq.utils.base import build_timing_summary


@runtime_checkable
class DeviceBackend(Protocol):
    """Unified synchronous, thread-safe interface for industrial and pluggable backends."""

    def connect(self) -> None: ...

    def disconnect(self) -> None: ...

    @property
    def is_connected(self) -> bool: ...

    def capabilities(self) -> DeviceCapabilities: ...

    def browse(
        self, parent_address: str | None = None, *, max_depth: int = 1
    ) -> list[dict[str, Any]]: ...

    def inspect_tag(self, address: str) -> TagSpec: ...

    def validate_tags(self, inputs: Sequence[TagSpec], outputs: Sequence[TagSpec]) -> None: ...

    def read_sync(self, inputs: Sequence[TagSpec]) -> SampleReading: ...

    def write_sync(self, outputs: Sequence[TagSpec], values: Mapping[str, float]) -> float: ...

    def pre_experiment(
        self, inputs: Sequence[TagSpec], outputs: Sequence[TagSpec]
    ) -> dict[str, float]: ...

    def safe_stop(
        self, outputs: Sequence[TagSpec], last_values: Mapping[str, float]
    ) -> dict[str, str]: ...

    def __enter__(self) -> DeviceBackend: ...

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None: ...


class IndustrialTiming:
    """Timing, RTT, quality, and Fieldbus stale-sample tracker for networked backends."""

    def __init__(
        self,
        protocol: str,
        endpoint: str,
        requested_s: float,
        channels: Sequence[str],
        *,
        source: str | None = None,
        stale_warning_ratio: float = 0.25,
    ) -> None:
        self.protocol = protocol
        self.endpoint = endpoint
        self.requested_s = float(requested_s)
        self.channels = list(channels)
        self.source = source or f"{protocol} host poll"
        self.stale_warning_ratio = float(stale_warning_ratio)

        self.rtts_s: list[float] = []
        self.host_overruns: int = 0
        self.quality_counts: dict[str, int] = {q.value: 0 for q in QualityCode}
        self.input_times: list[float] = []
        self.stale_samples: int = 0
        self.total_reads: int = 0
        self.saturated_writes: int = 0
        self.slew_limited_writes: int = 0
        self.safe_stop_results: dict[str, str] = {}
        self.error: str | None = None

        self._last_source_ts: dict[str, float] = {}
        self._unique_source_ts: dict[str, list[float]] = {ch: [] for ch in self.channels}

    def record_reading(self, reading: SampleReading) -> bool:
        """Record one synchronous reading and return True if any input timestamp was stale."""
        self.total_reads += 1
        self.rtts_s.append(max(0.0, float(reading.rtt_s)))

        stale_in_cycle = False
        for ch in self.channels:
            quality = reading.qualities.get(ch, QualityCode.GOOD)
            self.quality_counts[quality.value] = self.quality_counts.get(quality.value, 0) + 1
            src_ts = reading.source_times_s.get(ch)
            if src_ts is not None:
                prev = self._last_source_ts.get(ch)
                if prev is not None and src_ts == prev:
                    stale_in_cycle = True
                    if quality != QualityCode.STALE:
                        self.quality_counts["stale"] = self.quality_counts.get("stale", 0) + 1
                else:
                    self._last_source_ts[ch] = src_ts
                    self._unique_source_ts.setdefault(ch, []).append(src_ts)

        if stale_in_cycle:
            self.stale_samples += 1
        return stale_in_cycle

    @property
    def source_timestamps_available(self) -> bool:
        return any(bool(ts_list) for ts_list in self._unique_source_ts.values())

    @property
    def stale_ratio(self) -> float:
        if self.total_reads <= 1:
            return 0.0
        return self.stale_samples / float(self.total_reads - 1)

    @property
    def estimated_source_period_s(self) -> float | None:
        """Estimate the underlying Fieldbus/PLC update period from unique source timestamps."""
        if not self.stale_samples:
            return None
        deltas: list[float] = []
        for ts_list in self._unique_source_ts.values():
            if len(ts_list) >= 2:
                arr = np.diff(np.asarray(ts_list, dtype=np.float64))
                pos = arr[arr > 0]
                if pos.size:
                    deltas.extend(pos.tolist())
        if not deltas:
            return None
        return float(np.median(deltas))

    def rtt_summary_ms(self) -> dict[str, float]:
        if not self.rtts_s:
            return {}
        arr = np.asarray(self.rtts_s, dtype=np.float64) * 1000.0
        return {
            "min": float(arr.min()),
            "p50": float(np.percentile(arr, 50)),
            "p95": float(np.percentile(arr, 95)),
            "p99": float(np.percentile(arr, 99)),
            "max": float(arr.max()),
        }

    def analysis_issue(self) -> str | None:
        """Return a human-readable warning if network timing/staleness impairs analysis."""
        if self.error:
            return self.error
        if self.quality_counts.get("disconnected"):
            return "one or more samples disconnected"
        if self.quality_counts.get(QualityCode.BAD.value, 0) > 0:
            return "one or more samples reported BAD signal quality"
        if self.source_timestamps_available and self.stale_ratio > self.stale_warning_ratio:
            est = self.estimated_source_period_s
            est_txt = f" (~{est:.3g} s)" if est is not None else ""
            return (
                f"source updates slower than Ts = {self.requested_s:g} s{est_txt} "
                f"({self.stale_ratio * 100:.0f}% repeated timestamps); increase Ts for valid analysis"
            )
        if self.host_overruns > 0:
            return "host missed one or more polling deadlines; increase Ts"
        return None

    def to_timing_summary(
        self, times: Sequence[float] | np.ndarray, *, expected: int | None = None
    ) -> dict[str, Any]:
        """Build a ``timing.json`` payload compatible with ``pydaq.utils.base``."""
        industrial_meta: dict[str, Any] = {
            "protocol": self.protocol,
            "endpoint": self.endpoint,
            "rtt_ms": self.rtt_summary_ms(),
            "host_overruns": self.host_overruns,
            "quality_counts": dict(self.quality_counts),
            "source_timestamps_available": self.source_timestamps_available,
            "estimated_source_period_s": self.estimated_source_period_s,
            "stale_samples": self.stale_samples,
            "stale_ratio": round(self.stale_ratio, 4),
            "saturated_writes": self.saturated_writes,
            "slew_limited_writes": self.slew_limited_writes,
            "safe_stop": dict(self.safe_stop_results),
        }
        if self.error:
            industrial_meta["error"] = self.error
        summary = build_timing_summary(
            times,
            requested_s=self.requested_s,
            source=self.source,
            expected=expected,
            extra={"industrial": industrial_meta},
        )
        if self.source_timestamps_available and self.stale_ratio > self.stale_warning_ratio:
            summary["regular"] = False
        if self.error or self.quality_counts.get("bad") or self.quality_counts.get("disconnected"):
            summary["valid"] = False
        return summary
