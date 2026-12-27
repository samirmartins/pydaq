"""TDD integration tests for OpcUaSimServer and OpcUaBackend over real TCP OPC UA."""

from __future__ import annotations

import math
import time

import pytest

from pydaq.backends import (
    IndustrialTiming,
    QualityCode,
    SafeStopMode,
    SafeStopPolicy,
    TagSpec,
)
from pydaq.backends.opcua_backend import OpcUaBackend, OpcUaConfig
from pydaq.industrial_sim.opcua_server import OpcUaSimServer


@pytest.fixture(scope="module")
def opcua_server():
    server = OpcUaSimServer(plant_name="two_tank", port=0, update_period_s=0.02, noise_std=0.0)
    server.start()
    try:
        yield server
    finally:
        server.stop()


def test_opcua_connect_browse_inspect_and_typed_batch_io(opcua_server):
    cfg = OpcUaConfig(endpoint=opcua_server.endpoint, request_timeout_s=5.0)
    with OpcUaBackend(cfg) as backend:
        assert backend.is_connected is True
        caps = backend.capabilities()
        assert caps.protocol == "opcua"
        assert caps.supports_browse is True
        assert caps.supports_source_timestamps is True
        assert caps.supports_quality_codes is True

        top = backend.browse()
        names = [item["browse_name"] for item in top]
        assert any("PYDAQ_Plant" in n for n in names)

        # Inspect Float32 (MV_Valve, PV_Flow) and Double (PV_Level) metadata
        pv_level = backend.inspect_tag(opcua_server.node_ids["PV_Level"])
        pv_flow = backend.inspect_tag(opcua_server.node_ids["PV_Flow"])
        mv_valve = backend.inspect_tag(opcua_server.node_ids["MV_Valve"])

        assert pv_level.direction == "input"
        assert pv_level.read_only is True
        assert pv_level.unit == "cm"
        assert pv_level.min_eng == 0.0 and pv_level.max_eng == 50.0

        assert pv_flow.unit == "L/min"
        assert mv_valve.direction == "output"
        assert mv_valve.read_only is False
        assert mv_valve.unit == "%"
        assert mv_valve.min_eng == 0.0 and mv_valve.max_eng == 100.0

        # Writing to a Float32 output must succeed without BadTypeMismatch
        backend.validate_tags([pv_level, pv_flow], [mv_valve])
        initial = backend.pre_experiment([pv_level, pv_flow], [mv_valve])
        assert mv_valve.name in initial

        rtt = backend.write_sync([mv_valve], {mv_valve.name: 55.0})
        assert rtt >= 0.0
        time.sleep(0.15)
        reading = backend.read_sync([pv_level, pv_flow])
        assert reading.qualities[pv_level.name] == QualityCode.GOOD
        assert reading.source_times_s[pv_level.name] is not None
        assert reading.values[pv_level.name] > 0.0


def test_opcua_rejects_readonly_output_and_applies_safe_stop_modes(opcua_server):
    cfg = OpcUaConfig(endpoint=opcua_server.endpoint, request_timeout_s=5.0)
    with OpcUaBackend(cfg) as backend:
        pv_as_output = TagSpec(
            name="BadOut",
            address=opcua_server.node_ids["PV_Level"],
            direction="output",
            min_eng=0.0,
            max_eng=50.0,
        )
        with pytest.raises(ValueError, match="not writable"):
            backend.validate_tags([], [pv_as_output])

        mv_safe = TagSpec(
            name="MV_Valve",
            address=opcua_server.node_ids["MV_Valve"],
            direction="output",
            unit="%",
            min_eng=0.0,
            max_eng=100.0,
            safe_stop=SafeStopPolicy(
                mode=SafeStopMode.RELEASE_MODE,
                safe_value=12.5,
                mode_tag_address=opcua_server.node_ids["MODE_BLK_TARGET"],
                release_mode_value=0x08,
            ),
        )
        backend.pre_experiment([], [mv_safe])
        backend.write_sync([mv_safe], {"MV_Valve": 70.0})
        outcomes = backend.safe_stop([mv_safe], {"MV_Valve": 70.0})
        assert "applied" in outcomes["MV_Valve"]

        # Verify actual values on server after RELEASE_MODE safe_stop
        mv_read = TagSpec(name="MV_Valve", address=mv_safe.address, direction="input")
        mode_read = TagSpec(
            name="MODE", address=opcua_server.node_ids["MODE_BLK_TARGET"], direction="input"
        )
        check = backend.read_sync([mv_read, mode_read])
        assert math.isclose(check.values["MV_Valve"], 12.5, abs_tol=1e-3)
        assert int(check.values["MODE"]) == 0x08


def test_opcua_quality_fault_and_fieldbus_stale_detection():
    server = OpcUaSimServer(
        plant_name="fopdt",
        port=0,
        update_period_s=0.02,
        macrocycle_s=0.4,
        noise_std=0.0,
    )
    server.start()
    try:
        cfg = OpcUaConfig(endpoint=server.endpoint, request_timeout_s=5.0)
        pv = TagSpec(name="PV_Process", address=server.node_ids["PV_Process"], direction="input")
        with OpcUaBackend(cfg) as backend:
            timing = IndustrialTiming("opcua", server.endpoint, 0.04, ["PV_Process"])
            for _ in range(8):
                reading = backend.read_sync([pv])
                timing.record_reading(reading)
                time.sleep(0.03)
            # Polling at 30 ms on a 400 ms macrocycle must detect stale timestamps
            assert timing.stale_samples > 0

            # Inject UNCERTAIN and BAD quality + interlock trip on the server
            server.set_quality("uncertain")
            server.trigger_interlock(True)
            time.sleep(0.08)
            uncertain_reading = backend.read_sync([pv])
            assert uncertain_reading.qualities["PV_Process"] == QualityCode.UNCERTAIN

            server.set_quality("bad")
            time.sleep(0.08)
            bad_reading = backend.read_sync([pv])
            assert bad_reading.qualities["PV_Process"] == QualityCode.BAD
    finally:
        server.stop()


def test_opcua_recursive_browse_hold_policy_and_lifecycle_edges(opcua_server):
    from pydaq.backends import default_registry

    cfg = OpcUaConfig(endpoint=opcua_server.endpoint, request_timeout_s=5.0)
    backend = default_registry.create("opcua", cfg)
    with pytest.raises(RuntimeError, match="not connected"):
        backend.browse()

    backend.connect()
    backend.connect()  # idempotent
    try:
        tree = backend.browse(max_depth=2)
        plant_node = next(n for n in tree if n["browse_name"] == "PYDAQ_Plant")
        assert any(c["browse_name"] == "Process" for c in plant_node["children"])

        assert backend.pre_experiment([], []) == {}
        mv = TagSpec(
            name="MV_Valve",
            address=opcua_server.node_ids["MV_Valve"],
            direction="output",
            min_eng=0.0,
            max_eng=100.0,
            safe_stop=SafeStopPolicy(mode=SafeStopMode.HOLD),
        )
        assert backend.write_sync([mv], {}) == 0.0
        outcomes = backend.safe_stop([mv], {"MV_Valve": 33.0})
        assert "held_by_policy" in outcomes["MV_Valve"]
    finally:
        backend.disconnect()
        backend.disconnect()  # idempotent
