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
