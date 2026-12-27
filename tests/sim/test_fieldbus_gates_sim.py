"""Dry-run validation of Phase I-5 Fieldbus Gate A/B/C scripts against local simulators."""

from __future__ import annotations

import json
from pathlib import Path

from pydaq.backends import ConnectionProfile, TagSpec
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from pydaq.backends.opcua_backend import OpcUaBackend, OpcUaConfig
from pydaq.industrial_sim.modbus_server import ModbusTcpSimServer
from pydaq.industrial_sim.opcua_server import OpcUaSimServer
from tests.hardware.test_fieldbus_modbus import (
    run_modbus_gate_a,
    run_modbus_gate_b,
    run_modbus_gate_c,
)
from tests.hardware.test_fieldbus_opcua import (
    run_opcua_gate_a,
    run_opcua_gate_b,
    run_opcua_gate_c,
)


def test_smar_pd3_example_profiles_parse_cleanly():
    repo_root = Path(__file__).resolve().parents[2]
    for filename, expected_proto in (
        ("smar_pd3_df63_opcua.json", "opcua"),
        ("smar_pd3_df63_modbus.json", "modbus"),
    ):
        raw = json.loads((repo_root / "examples" / "profiles" / filename).read_text("utf-8"))
        prof = ConnectionProfile.from_dict(raw)
        assert prof.protocol == expected_proto
        assert len(prof.inputs) >= 1
        assert len(prof.outputs) >= 1


def test_opcua_field_gates_a_b_c_dry_run_on_sim(tmp_path):
    srv = OpcUaSimServer(plant_name="fopdt", port=0, update_period_s=0.02, noise_std=0.0)
    srv.start()
    try:
        backend = OpcUaBackend(OpcUaConfig(endpoint=srv.endpoint, request_timeout_s=5.0))
        pv = TagSpec(
            name="PV_Process", address=srv.node_ids["PV_Process"], direction="input", unit="%"
        )
        mv = TagSpec(
            name="MV_Valve",
            address=srv.node_ids["MV_Valve"],
            direction="output",
            unit="%",
            min_eng=0.0,
            max_eng=100.0,
        )

        res_a = run_opcua_gate_a(backend, pv, save_dir=tmp_path / "a", duration_s=0.25, ts_s=0.05)
        assert res_a["samples"] >= 4

        res_b = run_opcua_gate_b(
            backend,
            pv,
            mv,
            save_dir=tmp_path / "b",
            delta_eng=10.0,
            ts_s=0.05,
            step_duration_s=0.25,
            id_duration_s=0.6,
        )
        assert res_b["step_samples"] >= 4
        assert res_b["sysid_samples"] >= 8

        res_c = run_opcua_gate_c(
            backend, pv, mv, save_dir=tmp_path / "c", sp_delta=5.0, ts_s=0.05, n_steps=5
        )
        assert res_c["pid_steps"] == 5
        assert res_c["lqr_samples"] >= 4
        assert res_c["ddc_steps"] == 5
    finally:
        srv.stop()


def test_modbus_field_gates_a_b_c_dry_run_on_sim(tmp_path):
    srv = ModbusTcpSimServer(plant_name="fopdt", port=0, update_period_s=0.02, noise_std=0.0)
    srv.start()
    try:
        backend = ModbusBackend(ModbusConfig(host=srv.host, port=srv.port))
        pv = TagSpec(
            name="PV_Process",
            address="ir:10",
            direction="input",
            unit="%",
            metadata={"data_type": "float32"},
        )
        mv = TagSpec(
            name="MV_Valve",
            address="hr:10",
            direction="output",
            unit="%",
            min_eng=0.0,
            max_eng=100.0,
            metadata={"data_type": "float32"},
        )

        res_a = run_modbus_gate_a(backend, pv, save_dir=tmp_path / "a", duration_s=0.25, ts_s=0.05)
        assert res_a["samples"] >= 4

        res_b = run_modbus_gate_b(
            backend,
            pv,
            mv,
            save_dir=tmp_path / "b",
            delta_eng=10.0,
            ts_s=0.05,
            step_duration_s=0.25,
            id_duration_s=0.6,
        )
        assert res_b["step_samples"] >= 4
        assert res_b["sysid_samples"] >= 8

        res_c = run_modbus_gate_c(
            backend, pv, mv, save_dir=tmp_path / "c", sp_delta=5.0, ts_s=0.05, n_steps=5
        )
        assert res_c["pid_steps"] == 5
        assert res_c["lqr_samples"] >= 4
        assert res_c["ddc_steps"] == 5
    finally:
        srv.stop()
