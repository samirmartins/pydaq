"""TDD unit tests for Modbus register codec, endianness, addressing, and block batching."""

from __future__ import annotations

import math

import pytest

from pydaq.backends import TagSpec
from pydaq.backends.modbus_backend import (
    ModbusConfig,
    ModbusRegisterSpec,
    decode_registers,
    encode_registers,
    plan_register_reads,
    register_count,
    register_spec_from_tag,
)


@pytest.mark.parametrize("byte_order", ["big", "little"])
@pytest.mark.parametrize("word_order", ["big", "little"])
def test_modbus_codec_roundtrip_all_types_and_endianness(byte_order, word_order):
    cases = [
        ("uint16", 45000.0, 0.0),
        ("int16", -12345.0, 0.0),
        ("uint32", 3_000_000_123.0, 0.0),
        ("int32", -123_456_789.0, 0.0),
        ("float32", -42.625, 1e-5),
        ("float64", 123456.7890123, 1e-9),
        ("bool", 1.0, 0.0),
    ]
    for dtype, value, tol in cases:
        regs = encode_registers(value, dtype, byte_order=byte_order, word_order=word_order)
        assert len(regs) == register_count(dtype)
        decoded = decode_registers(regs, dtype, byte_order=byte_order, word_order=word_order)
        assert math.isclose(decoded, value, abs_tol=tol), (dtype, byte_order, word_order)


def test_modbus_codec_validation_and_integer_overflow():
    with pytest.raises(ValueError, match="Unsupported Modbus data_type"):
        register_count("complex128")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="out of range"):
        encode_registers(70000, "uint16")
    with pytest.raises(ValueError, match="out of range"):
        encode_registers(-40000, "int16")
    with pytest.raises(ValueError, match="Expected 2 registers"):
        decode_registers([0], "float32")


def test_register_spec_parsing_and_zero_based_offset():
    tag = TagSpec(
        name="PV_Level",
        address="ir:10",
        direction="input",
        unit="cm",
        metadata={"data_type": "float32", "word_order": "little"},
    )
    spec_zero = register_spec_from_tag(tag, zero_based=True)
    assert spec_zero == ModbusRegisterSpec(
        area="input", address=10, data_type="float32", word_order="little", byte_order="big"
    )
    spec_one = register_spec_from_tag(tag, zero_based=False)
    assert spec_one.address == 9

    bad_tag = TagSpec(name="Bad", address="invalid_addr", direction="input")
    with pytest.raises(ValueError, match="Invalid Modbus address"):
        register_spec_from_tag(bad_tag, zero_based=True)


def test_plan_register_reads_coalesces_nearby_blocks_by_area():
    specs = [
        ("a", ModbusRegisterSpec("input", 0, "uint16")),
        ("b", ModbusRegisterSpec("input", 2, "float32")),  # gap=1 <= 4 -> merged
        ("c", ModbusRegisterSpec("input", 20, "uint16")),  # gap=16 > 4 -> separate
        ("d", ModbusRegisterSpec("holding", 0, "float32")),  # different area -> separate
    ]
    batches = plan_register_reads(specs, max_batch_gap=4)
    assert len(batches) == 3
    first_area, first_start, first_count, first_items = batches[0]
    assert (first_area, first_start, first_count) == ("input", 0, 4)
    assert [name for name, _ in first_items] == ["a", "b"]


def test_modbus_config_validation():
    tcp = ModbusConfig(transport="tcp", host="127.0.0.1", port=5020, unit_id=1)
    assert tcp.endpoint_label() == "modbus-tcp://127.0.0.1:5020 (unit 1)"
    rtu = ModbusConfig(transport="rtu", serial_port="/dev/ttyUSB0", baudrate=19200, unit_id=2)
    assert "modbus-rtu:///dev/ttyUSB0" in rtu.endpoint_label()

    with pytest.raises(ValueError, match="serial_port"):
        ModbusConfig(transport="rtu", serial_port=None)
    with pytest.raises(ValueError, match="unit_id"):
        ModbusConfig(transport="tcp", unit_id=300)


def test_modbus_backend_error_and_edge_paths():
    from pydaq.backends import SafeStopMode, SafeStopPolicy, TagSpec
    from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig

    # Unreachable TCP endpoint raises ConnectionError
    bad_tcp = ModbusBackend(ModbusConfig(host="127.0.0.1", port=1, timeout_s=0.1, retries=0))
    with pytest.raises(ConnectionError, match="Could not connect"):
        bad_tcp.connect()
    assert bad_tcp.is_connected is False
    bad_tcp.disconnect()  # safe no-op

    # Nonexistent RTU port raises ConnectionError
    bad_rtu = ModbusBackend(
        ModbusConfig(
            transport="rtu",
            serial_port="/dev/nonexistent_pydaq_rtu_999",
            timeout_s=0.1,
            retries=0,
        )
    )
    with pytest.raises(ConnectionError, match="Could not connect"):
        bad_rtu.connect()

    # Disconnected safe_stop reports failed:... rather than raising
    out = TagSpec(
        name="u",
        address="hr:10:f32",
        direction="output",
        safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=0.0),
    )
    outcomes = bad_tcp.safe_stop([out], {"u": 1.0})
    assert outcomes["u"].startswith("failed:")


def test_opcua_helpers_and_runner_edge_cases():
    import datetime
    from types import SimpleNamespace

    from pydaq.backends import (
        BackendSessionContext,
        IndustrialTiming,
        QualityCode,
        SafeStopMode,
        SafeStopPolicy,
        TagSpec,
    )
    from pydaq.backends.opcua_backend import (
        OpcUaBackend,
        OpcUaConfig,
        _AsyncLoopBridge,
        _cast_for_variant,
        _map_status_code,
        _timestamp_to_epoch,
    )
    from pydaq.backends.runner import (
        _pace_next,
        run_polling_acquisition,
        run_polling_generation,
        run_polling_io_experiment,
    )
    from pydaq.industrial_sim.plant_models import FOPDTPlant, ThermalPlant
    from pydaq.utils.streaming import GrowableChannelBuffer, StopEvent

    # _AsyncLoopBridge closed error + idempotent close
    bridge = _AsyncLoopBridge()
    bridge.close()
    bridge.close()
    with pytest.raises(RuntimeError, match="already closed"):

        async def _noop():
            return None

        coro = _noop()
        try:
            bridge.submit(coro, timeout=0.5)
        finally:
            coro.close()

    # _map_status_code, _cast_for_variant, _timestamp_to_epoch
    assert _map_status_code(None) == QualityCode.GOOD
    fake_ua = SimpleNamespace(
        VariantType=SimpleNamespace(
            Boolean="b",
            SByte="sb",
            Byte="by",
            Int16="i16",
            UInt16="u16",
            Int32="i32",
            UInt32="u32",
            Int64="i64",
            UInt64="u64",
            Float="f32",
        )
    )
    assert _cast_for_variant(1.0, "b", fake_ua) is True
    assert _cast_for_variant(12.6, "i16", fake_ua) == 13
    assert _cast_for_variant(3.5, "f32", fake_ua) == 3.5

    assert _timestamp_to_epoch(None) is None
    assert _timestamp_to_epoch("not-a-datetime") is None
    naive = datetime.datetime(2026, 1, 1, 0, 0, 0)
    aware = datetime.datetime(2026, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc)
    assert _timestamp_to_epoch(naive) == _timestamp_to_epoch(aware)

    # OpcUaBackend connect failure cleans up bridge and safe_stop returns failed:...
    bad_opc = OpcUaBackend(OpcUaConfig(endpoint="opc.tcp://127.0.0.1:1/bad", request_timeout_s=0.3))
    with pytest.raises(Exception):
        bad_opc.connect()
    assert bad_opc.is_connected is False
    out_tag = TagSpec(
        name="mv",
        address="ns=2;s=MV",
        direction="output",
        min_eng=0.0,
        max_eng=100.0,
        safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=0.0),
    )
    assert bad_opc.safe_stop([out_tag], {"mv": 1.0})["mv"].startswith("failed:")

    # Plant edge cases (dt <= 0, dead_time > 0, ThermalPlant)
    fopdt = FOPDTPlant(dead_time=0.2, noise_std=0.0)
    fopdt.write_inputs({"MV_Valve": 5.0})
    with pytest.raises(ValueError):
        fopdt.step(0.0)
    fopdt.step(0.1)
    fopdt.step(0.15)
    assert fopdt.read_outputs()["PV_Process"] >= 0.0

    thermal = ThermalPlant(noise_std=0.0)
    thermal.write_inputs({"MV_Heater": 50.0})
    with pytest.raises(ValueError):
        thermal.step(0.0)
    thermal.step(1.0)
    assert thermal.read_outputs()["PV_Temp"] > 25.0

    # Runner edge cases: overrun counter, write_step with no outputs, early stop_event, failed safe_stop
    timing = IndustrialTiming("opcua", "dummy", 0.05, ["y"])
    _pace_next(0.0, 0, 0.05, StopEvent(), timing)
    assert timing.host_overruns == 1

    class _DummyBackend:
        is_connected = True

        def capabilities(self):
            from pydaq.backends import DeviceCapabilities

            return DeviceCapabilities(protocol="dummy", endpoint="mem://")

        def connect(self):
            pass

        def disconnect(self):
            pass

        def pre_experiment(self, inputs, outputs):
            return {t.name: 0.0 for t in outputs}

        def read_sync(self, inputs):
            from pydaq.backends import SampleReading

            return SampleReading(values={t.name: 1.0 for t in inputs}, host_time_s=0.0)

        def write_sync(self, outputs, values):
            return 0.0

        def safe_stop(self, outputs, last_values):
            raise RuntimeError("boom")

    dummy = _DummyBackend()
    in_tag = TagSpec(name="y", address="a", direction="input")
    with BackendSessionContext(dummy, [in_tag], [], ts=0.05) as ctx:
        assert ctx.write_step({"u": 1.0}) == 0.0

    with pytest.raises(ValueError, match="forced"):
        with BackendSessionContext(dummy, [in_tag], [out_tag], ts=0.05) as ctx:
            raise ValueError("forced")
    assert ctx.safe_stop_outcomes["mv"].startswith("failed:")

    # Early stop_event paths across all three polling runners
    stopped = StopEvent()
    stopped.set()
    buf1 = GrowableChannelBuffer(["y"])
    run_polling_acquisition(dummy, [in_tag], ts=0.05, duration=0.2, buffer=buf1, stop_event=stopped)
    assert buf1.count == 0
    buf2 = GrowableChannelBuffer(["mv"])
    run_polling_generation(dummy, [out_tag], [1.0, 2.0], ts=0.05, buffer=buf2, stop_event=stopped)
    assert buf2.count == 0
    buf3 = GrowableChannelBuffer(["y", "mv"])
    run_polling_io_experiment(
        dummy, [in_tag], [out_tag], [1.0, 2.0], ts=0.05, buffer=buf3, stop_event=stopped
    )
    assert buf3.count == 0
