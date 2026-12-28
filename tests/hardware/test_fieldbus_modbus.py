"""Opt-in Modbus field acceptance. See docs/industrial_safety.md."""

import os

import pytest

from pydaq.backends import TagSpec
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from tests.hardware.fieldbus import live_gate

pytestmark = [pytest.mark.fieldbus, pytest.mark.timeout(0)]


def _env_modbus_backend_and_tags() -> tuple[ModbusBackend, TagSpec, TagSpec | None]:
    host = os.environ.get("PYDAQ_MODBUS_HOST", "").strip()
    serial_port = os.getenv("PYDAQ_MODBUS_SERIAL_PORT")
    if not host and not serial_port:
        pytest.skip("Set PYDAQ_MODBUS_HOST to run live Modbus fieldbus tests.")
    pv_addr = os.environ.get("PYDAQ_MODBUS_PV_ADDR", "").strip()
    if not pv_addr:
        pytest.skip("Set PYDAQ_MODBUS_PV_ADDR (e.g. ir:10) to run live Modbus fieldbus tests.")
    mv_addr = os.environ.get("PYDAQ_MODBUS_MV_ADDR", "").strip()
    dtype = os.environ.get("PYDAQ_MODBUS_DTYPE", "float32")
    word_order = os.environ.get("PYDAQ_MODBUS_WORD_ORDER", "big")
    cfg = ModbusConfig(
        transport="rtu" if serial_port else "tcp",
        serial_port=serial_port,
        baudrate=int(os.getenv("PYDAQ_MODBUS_BAUDRATE", "9600")),
        bytesize=int(os.getenv("PYDAQ_MODBUS_BYTESIZE", "8")),
        parity=os.getenv("PYDAQ_MODBUS_PARITY", "N"),
        stopbits=int(os.getenv("PYDAQ_MODBUS_STOPBITS", "1")),
        host=host,
        port=int(os.environ.get("PYDAQ_MODBUS_PORT", "502")),
        unit_id=int(os.environ.get("PYDAQ_MODBUS_UNIT_ID", "1")),
        zero_based=os.environ.get("PYDAQ_MODBUS_ZERO_BASED", "1") == "1",
    )
    meta = {
        "byte_order": os.getenv("PYDAQ_MODBUS_BYTE_ORDER", "big"),
        "data_type": dtype,
        "word_order": word_order,
    }
    pv = TagSpec(
        name="PV",
        address=pv_addr,
        direction="input",
        unit=os.environ.get("PYDAQ_MODBUS_PV_UNIT", "%"),
        metadata=dict(meta),
    )
    mv = (
        TagSpec(
            name="MV",
            address=mv_addr,
            direction="output",
            unit=os.environ.get("PYDAQ_MODBUS_MV_UNIT", "%"),
            min_eng=float(os.environ.get("PYDAQ_MODBUS_MV_MIN", "0.0")),
            max_eng=float(os.environ.get("PYDAQ_MODBUS_MV_MAX", "100.0")),
            max_slew_rate=float(os.environ.get("PYDAQ_MODBUS_MV_SLEW", "5.0")),
            metadata=dict(meta),
        )
        if mv_addr
        else None
    )
    return ModbusBackend(cfg), pv, mv


@pytest.fixture(scope="module")
def progress():
    return {"passed": None}


def test_fieldbus_modbus_gate_a_readonly(tmp_path, progress):
    live_gate("A", "PYDAQ_MODBUS_", _env_modbus_backend_and_tags, progress["passed"], tmp_path)
    progress["passed"] = "A"


def test_fieldbus_modbus_gate_b_safe_open_loop(tmp_path, progress):
    live_gate("B", "PYDAQ_MODBUS_", _env_modbus_backend_and_tags, progress["passed"], tmp_path)
    progress["passed"] = "B"


def test_fieldbus_modbus_gate_c_closed_loop(tmp_path, progress):
    live_gate("C", "PYDAQ_MODBUS_", _env_modbus_backend_and_tags, progress["passed"], tmp_path)
    progress["passed"] = "C"
