"""Unit tests for pydaq.backends types and industrial safety guards."""

from __future__ import annotations

import math

import pytest

from pydaq.backends import (
    ActuatorGuard,
    CommunicationWatchdog,
    InterlockChecker,
    QualityCode,
    SafeStopMode,
    SafeStopPolicy,
    SampleReading,
    TagSpec,
)


def test_safe_stop_policy_validation():
    assert SafeStopPolicy().mode == SafeStopMode.HOLD
    assert SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=25.0).safe_value == 25.0
    rel = SafeStopPolicy(
        mode=SafeStopMode.RELEASE_MODE,
        safe_value=0.0,
        mode_tag_address="ns=2;s=PID.MODE_BLK.TARGET",
        release_mode_value=0x08,
    )
    assert rel.release_mode_value == 0x08

    with pytest.raises(ValueError, match="finite safe_value"):
        SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=None)
    with pytest.raises(ValueError, match="finite safe_value"):
        SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=float("nan"))
    with pytest.raises(ValueError, match="mode_tag_address"):
        SafeStopPolicy(mode=SafeStopMode.RELEASE_MODE, release_mode_value=0x08)
    with pytest.raises(ValueError, match="release_mode_value"):
        SafeStopPolicy(mode=SafeStopMode.RELEASE_MODE, mode_tag_address="ns=2;s=M")
    with pytest.raises(ValueError, match="safe_value must be finite"):
        SafeStopPolicy(
            mode=SafeStopMode.RELEASE_MODE,
            mode_tag_address="ns=2;s=M",
            release_mode_value=0x08,
            safe_value=float("inf"),
        )


def test_tag_spec_scaling_and_validation():
    tag = TagSpec(
        name="LIT_101",
        address="hr:0",
        direction="input",
        unit="cm",
        min_eng=0.0,
        max_eng=50.0,
        scale=0.005,
        offset=0.0,
    )
    assert tag.display_label() == "LIT_101 (cm)"
    assert math.isclose(tag.to_engineering(10000), 50.0)
    assert math.isclose(tag.to_raw(25.0), 5000.0)
    assert TagSpec(name="X", address="a", direction="input").display_label() == "X"

    with pytest.raises(ValueError, match="non-empty"):
        TagSpec(name=" ", address="a", direction="input")
    with pytest.raises(ValueError, match="non-empty"):
        TagSpec(name="X", address="", direction="input")
    with pytest.raises(ValueError, match="direction"):
        TagSpec(name="X", address="a", direction="invalid")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="read_only"):
        TagSpec(name="MV", address="a", direction="output", read_only=True)
    with pytest.raises(ValueError, match="scale"):
        TagSpec(name="X", address="a", direction="input", scale=0.0)
    with pytest.raises(ValueError, match="offset"):
        TagSpec(name="X", address="a", direction="input", offset=float("nan"))
    with pytest.raises(ValueError, match="finite"):
        TagSpec(name="X", address="a", direction="input", min_eng=float("-inf"), max_eng=10.0)
    with pytest.raises(ValueError, match="min_eng"):
        TagSpec(name="X", address="a", direction="input", min_eng=10.0, max_eng=10.0)
    with pytest.raises(ValueError, match="max_slew_rate"):
        TagSpec(name="X", address="a", direction="output", max_slew_rate=-1.0)


def test_actuator_guard_clamps_slew_limits_and_rejects_non_finite():
    mv = TagSpec(
        name="FV_101",
        address="ns=2;s=FV",
        direction="output",
        unit="%",
        min_eng=10.0,
        max_eng=80.0,
        max_slew_rate=20.0,
    )
    guard = ActuatorGuard([mv], initial_values={"FV_101": 40.0})

    # Slew rate: max delta in 0.5 s is 10.0 -> 40 -> 50 instead of 75
    out = guard.sanitize({"FV_101": 75.0}, dt_s=0.5)
    assert math.isclose(out["FV_101"], 50.0)
    assert guard.slew_limited_writes == 1
    assert guard.saturated_writes == 0

    # Saturation high without dt_s (no slew check)
    out = guard.sanitize({"FV_101": 95.0})
    assert math.isclose(out["FV_101"], 80.0)
    assert guard.saturated_writes == 1

    # Saturation low
    out = guard.sanitize({"FV_101": -5.0})
    assert math.isclose(out["FV_101"], 10.0)
    assert guard.saturated_writes == 2
    assert guard.last_values == {"FV_101": 10.0}

    with pytest.raises(ValueError, match="Non-finite"):
        guard.sanitize({"FV_101": float("nan")})
    with pytest.raises(KeyError, match="Unknown output tag"):
        guard.sanitize({"OTHER": 1.0})


def test_actuator_guard_requires_output_bounds():
    pv = TagSpec(name="PV", address="a", direction="input")
    with pytest.raises(ValueError, match="not an output"):
        ActuatorGuard([pv])

    unbounded = TagSpec(name="MV", address="a", direction="output")
    with pytest.raises(ValueError, match="min_eng and max_eng"):
        ActuatorGuard([unbounded])


def test_communication_watchdog_trips_after_threshold_and_resets():
    with pytest.raises(ValueError, match=">= 1"):
        CommunicationWatchdog(max_consecutive_bad=0)

    wd = CommunicationWatchdog(max_consecutive_bad=3)
    good = SampleReading(values={"PV": 1.0}, host_time_s=0.1, qualities={"PV": QualityCode.GOOD})
    bad = SampleReading(values={"PV": 1.0}, host_time_s=0.2, qualities={"PV": QualityCode.BAD})

    assert wd.evaluate(good, ["PV"]) is False
    assert wd.evaluate(bad, ["PV"]) is True
    assert wd.evaluate(bad, ["PV"]) is True
    assert wd.evaluate(good, ["PV"]) is False
    assert wd.consecutive_bad == 0

    assert wd.evaluate(bad, ["PV"]) is True
    assert wd.evaluate(bad, ["PV"]) is True
    with pytest.raises(RuntimeError, match="watchdog tripped"):
        wd.evaluate(bad, ["PV"])

    wd2 = CommunicationWatchdog(max_consecutive_bad=2)
    wd2.record_error("timeout 1")
    with pytest.raises(RuntimeError, match="timeout 2"):
        wd2.record_error("timeout 2")


def test_interlock_checker_verifies_bool_numeric_and_quality():
    mv = TagSpec(name="MV", address="a", direction="output", min_eng=0.0, max_eng=100.0)
    with pytest.raises(ValueError, match="direction='input'"):
        InterlockChecker(mv, False)

    trip = TagSpec(name="Trip", address="di:0", direction="input")
    checker = InterlockChecker(trip, expected_ok_value=False)

    checker.verify(SampleReading(values={"Trip": 0.0}, host_time_s=0.0))

    with pytest.raises(RuntimeError, match="tripped"):
        checker.verify(SampleReading(values={"Trip": 1.0}, host_time_s=0.1))
    with pytest.raises(RuntimeError, match="invalid quality"):
        checker.verify(
            SampleReading(
                values={"Trip": 0.0},
                host_time_s=0.2,
                qualities={"Trip": QualityCode.BAD},
            )
        )
    with pytest.raises(RuntimeError, match="missing"):
        checker.verify(SampleReading(values={}, host_time_s=0.3))
