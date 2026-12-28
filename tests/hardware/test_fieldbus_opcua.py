"""Opt-in OpcUa field acceptance. See docs/industrial_safety.md."""

import os

import pytest

from pydaq.backends import TagSpec
from pydaq.backends.opcua_backend import OpcUaBackend, OpcUaConfig
from tests.hardware.fieldbus import live_gate

pytestmark = [pytest.mark.fieldbus, pytest.mark.timeout(0)]


def _env_opcua_backend_and_tags() -> tuple[OpcUaBackend, TagSpec, TagSpec | None]:
    endpoint = os.environ.get("PYDAQ_OPCUA_ENDPOINT", "").strip()
    if not endpoint:
        pytest.skip("Set PYDAQ_OPCUA_ENDPOINT to run live OPC UA fieldbus tests.")
    pv_node = os.environ.get("PYDAQ_OPCUA_PV_NODE", "").strip()
    if not pv_node:
        pytest.skip("Set PYDAQ_OPCUA_PV_NODE to run live OPC UA fieldbus tests.")
    mv_node = os.environ.get("PYDAQ_OPCUA_MV_NODE", "").strip()
    cfg = OpcUaConfig(
        endpoint=endpoint,
        cert_path=os.getenv("PYDAQ_OPCUA_CERT_PATH"),
        key_path=os.getenv("PYDAQ_OPCUA_KEY_PATH"),
        server_cert_path=os.getenv("PYDAQ_OPCUA_SERVER_CERT_PATH"),
        security_policy=os.environ.get("PYDAQ_OPCUA_SECURITY", "None"),
        username=os.environ.get("PYDAQ_OPCUA_USER") or None,
        password=os.environ.get("PYDAQ_OPCUA_PASSWORD") or None,
    )
    pv = TagSpec(
        name="PV",
        address=pv_node,
        direction="input",
        unit=os.environ.get("PYDAQ_OPCUA_PV_UNIT", "%"),
    )
    mv = (
        TagSpec(
            name="MV",
            address=mv_node,
            direction="output",
            unit=os.environ.get("PYDAQ_OPCUA_MV_UNIT", "%"),
            min_eng=float(os.environ.get("PYDAQ_OPCUA_MV_MIN", "0.0")),
            max_eng=float(os.environ.get("PYDAQ_OPCUA_MV_MAX", "100.0")),
            max_slew_rate=float(os.environ.get("PYDAQ_OPCUA_MV_SLEW", "5.0")),
        )
        if mv_node
        else None
    )
    return OpcUaBackend(cfg), pv, mv


@pytest.fixture(scope="module")
def progress():
    return {"passed": None}


def test_fieldbus_opcua_gate_a_readonly(tmp_path, progress):
    live_gate("A", "PYDAQ_OPCUA_", _env_opcua_backend_and_tags, progress["passed"], tmp_path)
    progress["passed"] = "A"


def test_fieldbus_opcua_gate_b_safe_open_loop(tmp_path, progress):
    live_gate("B", "PYDAQ_OPCUA_", _env_opcua_backend_and_tags, progress["passed"], tmp_path)
    progress["passed"] = "B"


def test_fieldbus_opcua_gate_c_closed_loop(tmp_path, progress):
    live_gate("C", "PYDAQ_OPCUA_", _env_opcua_backend_and_tags, progress["passed"], tmp_path)
    progress["passed"] = "C"
