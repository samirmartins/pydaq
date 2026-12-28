"""Dry-run validation of Phase I-5 Fieldbus Gate A/B/C scripts against local simulators."""

from __future__ import annotations

import json
from pathlib import Path

from pydaq.backends import (
    ConnectionProfile,
    InterlockChecker,
    QualityCode,
    SafeStopMode,
    SafeStopPolicy,
    TagSpec,
)
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from pydaq.backends.opcua_backend import OpcUaBackend, OpcUaConfig
from pydaq.industrial_sim.modbus_server import ModbusTcpSimServer
from pydaq.industrial_sim.opcua_server import OpcUaSimServer
from tests.hardware.fieldbus import gate_a, gate_b, gate_c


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
    srv.plant.tau, srv.plant.dead_time = 0.18, 0.02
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
            max_slew_rate=100.0,
        )

        res_a = gate_a(backend, pv, save_dir=tmp_path / "a", duration_s=0.25, ts_s=0.05)
        assert res_a["samples"] >= 4

        res_b = gate_b(
            backend,
            pv,
            mv,
            save_dir=tmp_path / "b",
            delta_eng=10.0,
            ts_s=0.05,
            step_duration_s=0.25,
            id_duration_s=3.5,
            tolerance=0.001,
            rrse_limit=0.55,
        )
        assert res_b["step_samples"] >= 4
        assert res_b["sysid_samples"] >= 8

        trip = srv.node_ids["Interlock_Trip"] if isinstance(srv, OpcUaSimServer) else "di:0"
        interlock = InterlockChecker(
            TagSpec("Trip", trip, "input", metadata={"data_type": "bool"}), False
        )
        res_c = gate_c(
            backend,
            pv,
            mv,
            save_dir=tmp_path / "c",
            sp_delta=5.0,
            ts_s=0.05,
            n_steps=40,
            interlock=interlock,
            delta_eng=10,
            tolerance=0.001,
            tracking=0.6,
            pid_gains=[0.9, 3, 0],
            lqr_abqr=[0.75, 0.3, 1, 1],
            rho=[0.5, -0.3],
            settle_s=0.85,
        )
        assert res_c["pid_steps"] == 40
        assert res_c["lqr_samples"] >= 4
        assert res_c["ddc_steps"] == 40
    finally:
        srv.stop()


def test_modbus_field_gates_a_b_c_dry_run_on_sim(tmp_path):
    srv = ModbusTcpSimServer(plant_name="fopdt", port=0, update_period_s=0.02, noise_std=0.0)
    srv.plant.tau, srv.plant.dead_time = 0.18, 0.02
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
            max_slew_rate=100.0,
            metadata={"data_type": "float32"},
        )

        res_a = gate_a(backend, pv, save_dir=tmp_path / "a", duration_s=0.25, ts_s=0.05)
        assert res_a["samples"] >= 4

        res_b = gate_b(
            backend,
            pv,
            mv,
            save_dir=tmp_path / "b",
            delta_eng=10.0,
            ts_s=0.05,
            step_duration_s=0.25,
            id_duration_s=3.5,
            tolerance=0.001,
            rrse_limit=0.55,
        )
        assert res_b["step_samples"] >= 4
        assert res_b["sysid_samples"] >= 8

        trip = srv.node_ids["Interlock_Trip"] if isinstance(srv, OpcUaSimServer) else "di:0"
        interlock = InterlockChecker(
            TagSpec("Trip", trip, "input", metadata={"data_type": "bool"}), False
        )
        res_c = gate_c(
            backend,
            pv,
            mv,
            save_dir=tmp_path / "c",
            sp_delta=5.0,
            ts_s=0.05,
            n_steps=40,
            interlock=interlock,
            delta_eng=10,
            tolerance=0.001,
            tracking=0.6,
            pid_gains=[0.9, 3, 0],
            lqr_abqr=[0.75, 0.3, 1, 1],
            rho=[0.5, -0.3],
            settle_s=0.85,
        )
        assert res_c["pid_steps"] == 40
        assert res_c["lqr_samples"] >= 4
        assert res_c["ddc_steps"] == 40
    finally:
        srv.stop()


def test_field_acceptance_rejects_false_positives():
    from types import SimpleNamespace

    import pytest

    from tests.hardware.fieldbus import check_model, check_stop, check_tracking

    with pytest.raises(AssertionError, match="tracking"):
        check_tracking([10] * 20, 12, 0.5)
    with pytest.raises(AssertionError, match="tracking"):
        check_tracking([10] * 19 + [12], 12, 0.5)
    check_tracking([10, 11, 12, 12, 12], 12, 0.5)
    with pytest.raises(AssertionError, match="model"):
        check_model(SimpleNamespace(identification_error="bad", acquired_model=None), 0.35)
    mv = TagSpec(
        "MV",
        "hr:10",
        "output",
        min_eng=0,
        max_eng=100,
        safe_stop=SafeStopPolicy(SafeStopMode.SAFE_VALUE, 20),
    )
    with pytest.raises(AssertionError, match="stop"):
        check_stop(None, mv, {"MV": "failed"}, 0.01)
    backend = SimpleNamespace(
        read_sync=lambda tags: SimpleNamespace(
            values={"MV": 21}, qualities={"MV": QualityCode.GOOD}
        )
    )
    with pytest.raises(AssertionError, match="readback"):
        check_stop(backend, mv, {"MV": "applied:safe_value(20)"}, 0.01)


def test_field_opcua_certificates(monkeypatch, tmp_path):
    from tests.hardware.test_fieldbus_opcua import _env_opcua_backend_and_tags

    for name, value in {
        "ENDPOINT": "opc.tcp://localhost:4840",
        "PV_NODE": "ns=2;s=PV",
        "SECURITY": "Basic256Sha256_SignAndEncrypt",
    }.items():
        monkeypatch.setenv("PYDAQ_OPCUA_" + name, value)
    for name in ("CERT_PATH", "KEY_PATH", "SERVER_CERT_PATH"):
        path = tmp_path / name
        path.touch()
        monkeypatch.setenv("PYDAQ_OPCUA_" + name, str(path))
    backend, _, _ = _env_opcua_backend_and_tags()
    assert backend.config.server_cert_path == str(tmp_path / "SERVER_CERT_PATH")


def test_live_permissions_and_sequence(monkeypatch, tmp_path):
    import pytest

    from tests.hardware.fieldbus import field_interlock, live_gate

    def unexpected_connection():
        pytest.fail("A blocked stage tried to connect")

    monkeypatch.delenv("PYDAQ_FIELDBUS_ALLOW_WRITE", raising=False)
    monkeypatch.setenv("PYDAQ_FIELDBUS_ALLOW_CLOSED_LOOP", "1")
    with pytest.raises(pytest.skip.Exception):
        live_gate("C", "PYDAQ_MODBUS_", unexpected_connection, "B", tmp_path)
    monkeypatch.setenv("PYDAQ_FIELDBUS_ALLOW_WRITE", "1")
    for stage in ("B", "C"):
        with pytest.raises(AssertionError, match="order"):
            live_gate(stage, "PYDAQ_MODBUS_", unexpected_connection, None, tmp_path)
    monkeypatch.setenv("PYDAQ_MODBUS_INTERLOCK", "di:0")
    monkeypatch.setenv("PYDAQ_MODBUS_INTERLOCK_OK", "false")
    checker = field_interlock("PYDAQ_MODBUS_")
    assert checker.tag.metadata["data_type"] == "bool" and checker.expected_ok_value is False
    monkeypatch.delenv("PYDAQ_MODBUS_INTERLOCK")
    with pytest.raises(AssertionError, match="interlock"):
        live_gate("C", "PYDAQ_MODBUS_", unexpected_connection, "B", tmp_path)


def test_control_session_closes_on_cancel():
    from types import SimpleNamespace
    from unittest.mock import Mock

    import pytest

    from tests.hardware.fieldbus import run_interactive

    controller = SimpleNamespace(
        period=0.05, update_plot_backend=Mock(side_effect=KeyboardInterrupt), close_backend=Mock()
    )
    with pytest.raises(KeyboardInterrupt):
        run_interactive(controller, None, None, 5, 0.01, 0.1)
    controller.close_backend.assert_called_once()
