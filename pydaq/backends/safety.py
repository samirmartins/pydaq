"""Defense-in-depth safety guards for industrial actuation and communication."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from pydaq.backends.types import QualityCode, SafeStopMode, SampleReading, TagSpec


class ActuatorGuard:
    """Enforces finite checks, hard engineering bounds, and slew-rate limits on outputs."""

    def __init__(
        self,
        outputs: Sequence[TagSpec],
        *,
        initial_values: Mapping[str, float] | None = None,
    ) -> None:
        self._outputs: dict[str, TagSpec] = {}
        for tag in outputs:
            if tag.direction != "output":
                raise ValueError(f"[PYDAQ] ActuatorGuard tag {tag.name!r} is not an output.")
            if tag.read_only:
                raise ValueError(f"[PYDAQ] Output tag {tag.name!r} is read-only.")
            if tag.min_eng is None or tag.max_eng is None:
                raise ValueError(
                    f"[PYDAQ] Output tag {tag.name!r} must define finite min_eng and max_eng "
                    "engineering bounds before actuation."
                )
            self._outputs[tag.name] = tag

        self._last_values: dict[str, float] = {}
        if initial_values:
            for name, value in initial_values.items():
                if name in self._outputs and math.isfinite(value):
                    self._last_values[name] = float(value)

        for name, tag in self._outputs.items():
            assert tag.min_eng is not None and tag.max_eng is not None
            if tag.max_slew_rate is not None and (
                name not in self._last_values
                or not tag.min_eng <= self._last_values[name] <= tag.max_eng
            ):
                raise ValueError(
                    f"Invalid or unknown initial value for slew-limited output {name!r}."
                )

        self.saturated_writes: int = 0
        self.slew_limited_writes: int = 0

    @property
    def last_values(self) -> dict[str, float]:
        return dict(self._last_values)

    def sanitize(
        self,
        requested: Mapping[str, float],
        *,
        dt_s: float | None = None,
        apply: Callable[[dict[str, float]], None] | None = None,
    ) -> dict[str, float]:
        """Validate, slew-limit, and clamp requested output values in engineering units."""
        safe: dict[str, float] = {}
        saturated = slew_limited = 0
        for name, raw_val in requested.items():
            if name not in self._outputs:
                raise KeyError(f"[PYDAQ] Unknown output tag {name!r} in ActuatorGuard.")
            val = float(raw_val)
            if not math.isfinite(val):
                raise ValueError(
                    f"[PYDAQ] Non-finite command ({raw_val!r}) rejected for output tag {name!r}."
                )

            tag = self._outputs[name]
            assert tag.min_eng is not None and tag.max_eng is not None

            if tag.max_slew_rate is not None and dt_s is not None and dt_s > 0.0:
                prev = self._last_values.get(name)
                if prev is not None:
                    max_delta = tag.max_slew_rate * dt_s
                    delta = val - prev
                    if abs(delta) > max_delta:
                        val = prev + math.copysign(max_delta, delta)
                        slew_limited += 1

            if val < tag.min_eng:
                val = tag.min_eng
                saturated += 1
            elif val > tag.max_eng:
                val = tag.max_eng
                saturated += 1

            safe[name] = val
        if apply is not None:
            apply(safe)
        self._last_values.update(safe)
        self.saturated_writes += saturated
        self.slew_limited_writes += slew_limited
        return safe


class CommunicationWatchdog:
    """Tracks consecutive bad-quality or failed readings and trips after a threshold."""

    def __init__(self, *, max_consecutive_bad: int = 3) -> None:
        if max_consecutive_bad < 1:
            raise ValueError("[PYDAQ] max_consecutive_bad must be >= 1.")
        self.max_consecutive_bad = int(max_consecutive_bad)
        self.consecutive_bad: int = 0
        self.total_bad_cycles: int = 0

    def evaluate(self, reading: SampleReading, channels: Sequence[str]) -> bool:
        """Evaluate a reading; return True when controllers should hold integral/state.

        Raises ``RuntimeError`` once ``max_consecutive_bad`` consecutive failures occur.
        """
        bad_channels = [
            ch
            for ch in channels
            if reading.qualities.get(ch, QualityCode.GOOD)
            in (QualityCode.BAD, QualityCode.DISCONNECTED)
        ]
        if not bad_channels:
            self.consecutive_bad = 0
            return False

        self.consecutive_bad += 1
        self.total_bad_cycles += 1
        if self.consecutive_bad >= self.max_consecutive_bad:
            raise RuntimeError(
                f"[PYDAQ] Communication watchdog tripped after {self.consecutive_bad} consecutive "
                f"bad-quality cycles on channels: {', '.join(bad_channels)}."
            )
        return True

    def record_error(self, detail: str) -> None:
        """Record a transport/timeout error and raise once threshold is reached."""
        self.consecutive_bad += 1
        self.total_bad_cycles += 1
        if self.consecutive_bad >= self.max_consecutive_bad:
            raise RuntimeError(
                f"[PYDAQ] Communication watchdog tripped after {self.consecutive_bad} consecutive "
                f"errors: {detail}"
            )


class InterlockChecker:
    """Optional external plant interlock verifier (e.g., trip flag or mode check)."""

    def __init__(self, interlock_tag: TagSpec, expected_ok_value: Any) -> None:
        if interlock_tag.direction != "input":
            raise ValueError("[PYDAQ] Interlock tag must have direction='input'.")
        self.tag = interlock_tag
        self.expected_ok_value = expected_ok_value

    def verify(self, reading: SampleReading) -> None:
        """Raise ``RuntimeError`` if the interlock tag is bad, missing, or tripped."""
        quality = reading.qualities.get(self.tag.name, QualityCode.GOOD)
        if quality in (QualityCode.BAD, QualityCode.DISCONNECTED):
            raise RuntimeError(
                f"[PYDAQ] Interlock tag {self.tag.name!r} has invalid quality ({quality.value})."
            )
        if self.tag.name not in reading.values:
            raise RuntimeError(f"[PYDAQ] Interlock tag {self.tag.name!r} missing from reading.")
        actual = reading.values[self.tag.name]
        expected = self.expected_ok_value
        ok = bool(actual) == expected if isinstance(expected, bool) else actual == expected
        if not ok:
            raise RuntimeError(
                f"[PYDAQ] Plant interlock {self.tag.name!r} tripped "
                f"(actual={actual!r}, expected={expected!r})."
            )


def stop_outputs(
    backend: Any, outputs: Sequence[TagSpec], last_values: Mapping[str, float]
) -> dict[str, str]:
    """Attempt the safe value and mode release independently, with one transport retry."""
    outcomes = {}
    retried = False
    for tag in outputs:
        policy = tag.safe_stop
        if policy.mode == SafeStopMode.HOLD:
            outcomes[tag.name] = f"held_by_policy({last_values.get(tag.name)})"
            continue
        writes: list[tuple[TagSpec, Any]] = []
        if policy.safe_value is not None:
            writes.append((tag, policy.safe_value))
        if policy.mode == SafeStopMode.RELEASE_MODE and policy.mode_tag_address:
            addr = policy.mode_tag_address
            meta = dict(policy.mode_tag_metadata)
            default = "bool" if addr.lower().startswith(("coil:", "co:")) else "uint16"
            meta["data_type"] = policy.mode_tag_data_type or meta.get("data_type", default)
            writes.append(
                (TagSpec("_mode_release", addr, "output", metadata=meta), policy.release_mode_value)
            )
        errors = []
        for target, value in writes:
            try:
                try:
                    backend.write_sync([target], {target.name: value})
                except (OSError, RuntimeError) as exc:
                    if retried or (isinstance(exc, RuntimeError) and backend.is_connected):
                        raise
                    retried = True
                    backend.reconnect_for_stop()
                    backend.write_sync([target], {target.name: value})
            except Exception as exc:
                errors.append(str(exc))
        outcomes[tag.name] = (
            "failed:" + ", ".join(errors)
            if errors
            else f"applied:{policy.mode.value}({policy.safe_value})"
        )
    return outcomes
