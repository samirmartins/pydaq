"""Protocol-agnostic data types for industrial and pluggable PYDAQ backends.

This module intentionally has zero Qt or pyqtgraph imports so ``pydaq.backends``
remains lightweight and usable in headless scripts, servers, and CI.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal


class QualityCode(str, Enum):
    """Normalized signal quality status across industrial protocols."""

    GOOD = "good"
    UNCERTAIN = "uncertain"
    BAD = "bad"
    STALE = "stale"
    DISCONNECTED = "disconnected"


class SafeStopMode(str, Enum):
    """Actuator behavior executed when a session ends, is cancelled, or aborts."""

    HOLD = "hold"
    SAFE_VALUE = "safe_value"
    RELEASE_MODE = "release_mode"


@dataclass(frozen=True)
class SafeStopPolicy:
    """Explicit safe-stop configuration for an output tag."""

    mode: SafeStopMode = SafeStopMode.HOLD
    safe_value: float | None = None
    mode_tag_address: str | None = None
    release_mode_value: Any = None
    mode_tag_data_type: str | None = None
    mode_tag_metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.mode == SafeStopMode.SAFE_VALUE:
            if self.safe_value is None or not math.isfinite(self.safe_value):
                raise ValueError(
                    "[PYDAQ] SafeStopPolicy with mode=SAFE_VALUE requires a finite safe_value."
                )
        if self.mode == SafeStopMode.RELEASE_MODE:
            if not self.mode_tag_address:
                raise ValueError(
                    "[PYDAQ] SafeStopPolicy with mode=RELEASE_MODE requires mode_tag_address."
                )
            if self.release_mode_value is None:
                raise ValueError(
                    "[PYDAQ] SafeStopPolicy with mode=RELEASE_MODE requires release_mode_value."
                )
            if self.safe_value is not None and not math.isfinite(self.safe_value):
                raise ValueError("[PYDAQ] SafeStopPolicy safe_value must be finite.")


@dataclass(frozen=True)
class TagSpec:
    """Protocol-agnostic channel/tag descriptor in engineering units."""

    name: str
    address: str
    direction: Literal["input", "output"]
    unit: str = ""
    min_eng: float | None = None
    max_eng: float | None = None
    scale: float = 1.0
    offset: float = 0.0
    max_slew_rate: float | None = None
    safe_stop: SafeStopPolicy = field(default_factory=SafeStopPolicy)
    read_only: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("[PYDAQ] TagSpec.name must be a non-empty string.")
        if not self.address or not self.address.strip():
            raise ValueError("[PYDAQ] TagSpec.address must be a non-empty string.")
        if self.direction not in ("input", "output"):
            raise ValueError(f"[PYDAQ] Invalid TagSpec.direction: {self.direction!r}.")
        if self.direction == "output" and self.read_only:
            raise ValueError(f"[PYDAQ] Output tag {self.name!r} cannot be marked read_only.")
        if not math.isfinite(self.scale) or self.scale == 0.0:
            raise ValueError(
                f"[PYDAQ] TagSpec.scale must be finite and non-zero for {self.name!r}."
            )
        if not math.isfinite(self.offset):
            raise ValueError(f"[PYDAQ] TagSpec.offset must be finite for {self.name!r}.")
        if any(v is not None and not math.isfinite(v) for v in (self.min_eng, self.max_eng)):
            raise ValueError(f"[PYDAQ] Engineering bounds must be finite for {self.name!r}.")
        safe = self.safe_stop.safe_value
        if safe is not None and (
            not math.isfinite(safe)
            or (self.min_eng is not None and safe < self.min_eng)
            or (self.max_eng is not None and safe > self.max_eng)
        ):
            raise ValueError(f"[PYDAQ] Safe value outside engineering bounds for {self.name!r}.")
        if self.min_eng is not None and self.max_eng is not None:
            if self.min_eng >= self.max_eng:
                raise ValueError(
                    f"[PYDAQ] TagSpec min_eng ({self.min_eng}) must be < max_eng ({self.max_eng}) "
                    f"for {self.name!r}."
                )
        if self.max_slew_rate is not None:
            if not math.isfinite(self.max_slew_rate) or self.max_slew_rate <= 0.0:
                raise ValueError(
                    f"[PYDAQ] TagSpec.max_slew_rate must be positive and finite for {self.name!r}."
                )

    def to_engineering(self, raw_value: float) -> float:
        """Convert a protocol raw reading to engineering units."""
        return float(self.scale * raw_value + self.offset)

    def to_raw(self, eng_value: float) -> float:
        """Convert an engineering value to protocol raw units."""
        return float((eng_value - self.offset) / self.scale)

    def display_label(self) -> str:
        """Human-readable label including engineering unit when available."""
        return f"{self.name} ({self.unit})" if self.unit else self.name


@dataclass(frozen=True)
class SampleReading:
    """Single synchronous scan returned by a ``DeviceBackend``."""

    values: dict[str, float]
    host_time_s: float
    source_times_s: dict[str, float | None] = field(default_factory=dict)
    qualities: dict[str, QualityCode] = field(default_factory=dict)
    rtt_s: float = 0.0


@dataclass(frozen=True)
class DeviceCapabilities:
    """Declared protocol and timing capabilities of a backend instance."""

    protocol: str
    endpoint: str
    supports_browse: bool = False
    supports_subscription: bool = False
    supports_source_timestamps: bool = False
    supports_quality_codes: bool = False
    recommended_min_ts_s: float = 0.1
    engineering_units_native: bool = True
    is_simulated: bool = False
