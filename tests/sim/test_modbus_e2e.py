"""TDD E2E tests for ModbusTcpSimServer and ModbusBackend across all 7 core operations."""

from __future__ import annotations

import json
import math

import numpy as np
import pytest
from scipy import signal as sp_signal

from pydaq.backends import (
    InterlockChecker,
    SafeStopMode,
    SafeStopPolicy,
    TagSpec,
    benchmark_modbus,
    default_registry,
)
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from pydaq.data_acquisition import DataAcquisition
from pydaq.data_driven_control import DataDrivenControl, create_default_ncbt_basis
from pydaq.industrial_sim.modbus_server import ModbusTcpSimServer
from pydaq.lqr_control import LQRControl
from pydaq.open_loop_experiment import OpenLoopExperiment
from pydaq.pid_control import PIDControl
from pydaq.signal_generation import SignalGeneration
from pydaq.system_identification import SystemIdentification


@pytest.fixture
def fopdt_modbus():
    server = ModbusTcpSimServer(plant_name="fopdt", port=0, update_period_s=0.02, noise_std=0.0)
    server.start()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture(scope="module")
def two_tank_modbus():
    server = ModbusTcpSimServer(plant_name="two_tank", port=0, update_period_s=0.02, noise_std=0.0)
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _fopdt_tags(*, safe_val: float = 0.0):
    pv_u16 = TagSpec(
        name="PV_Scaled",
        address="ir:0",
        direction="input",
        unit="%",
        scale=0.01,
        metadata={"data_type": "uint16"},
    )
    pv_f32 = TagSpec(
        name="PV_Process",
        address="ir:10",
        direction="input",
        unit="%",
        metadata={"data_type": "float32", "word_order": "big"},
    )
    mv_f32 = TagSpec(
        name="MV_Valve",
        address="hr:10",
        direction="output",
        unit="%",
        min_eng=0.0,
        max_eng=100.0,
        metadata={"data_type": "float32", "word_order": "big"},
        safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=safe_val),
    )
    return pv_u16, pv_f32, mv_f32


def test_modbus_backend_validation_and_safe_stop_release_coil(fopdt_modbus):
    cfg = ModbusConfig(transport="tcp", host=fopdt_modbus.host, port=fopdt_modbus.port, unit_id=1)
    backend = default_registry.create("modbus", cfg)
    with pytest.raises(RuntimeError, match="not connected"):
        backend.read_sync([])

    bad_out = TagSpec(
        name="ReadOnlyInput",
        address="ir:0",
        direction="output",
        min_eng=0.0,
        max_eng=100.0,
        metadata={"data_type": "uint16"},
    )
    with backend:
        assert backend.capabilities().protocol == "modbus_tcp"
        with pytest.raises(ValueError, match="read-only"):
            backend.validate_tags([], [bad_out])

        mv = TagSpec(
            name="MV_Valve",
            address="hr:10",
            direction="output",
            min_eng=0.0,
            max_eng=100.0,
            metadata={"data_type": "float32"},
            safe_stop=SafeStopPolicy(
                mode=SafeStopMode.RELEASE_MODE,
                safe_value=15.0,
                mode_tag_address="coil:0",
                release_mode_value=0,
            ),
        )
        backend.pre_experiment([], [mv])
        backend.write_sync([mv], {"MV_Valve": 60.0})
        outcomes = backend.safe_stop([mv], {"MV_Valve": 60.0})
        assert "applied:release_mode" in outcomes["MV_Valve"]
        check_mv = TagSpec(
            name="MV", address="hr:10", direction="input", metadata={"data_type": "float32"}
        )
        check_coil = TagSpec(
            name="Enable", address="coil:0", direction="input", metadata={"data_type": "bool"}
        )
        res = backend.read_sync([check_mv, check_coil])
        assert math.isclose(res.values["MV"], 15.0, abs_tol=1e-3)
        assert res.values["Enable"] == 0.0

        # Also exercise browse, inspect_tag, 16-bit FC06 write_register, and HOLD safe_stop
        assert backend.browse() == []
        inspected = backend.inspect_tag("hr:0")
        assert inspected.direction == "output" and inspected.read_only is False
        u16_mv = TagSpec(
            name="MV_U16",
            address="hr:0",
            direction="output",
            min_eng=0.0,
            max_eng=100.0,
            scale=0.01,
            metadata={"data_type": "uint16"},
            safe_stop=SafeStopPolicy(mode=SafeStopMode.HOLD),
        )
        backend.write_sync([u16_mv], {"MV_U16": 25.0})
        assert "held_by_policy" in backend.safe_stop([u16_mv], {"MV_U16": 25.0})["MV_U16"]
        assert backend.read_sync([]).values == {}

    rtu_backend = ModbusBackend(ModbusConfig(transport="rtu", serial_port="/dev/ttyS0", unit_id=2))
    assert rtu_backend.capabilities().protocol == "modbus_rtu"


def test_e2e_modbus_daq_siggen_openloop_sysid(fopdt_modbus, tmp_path):
    pv_u16, pv_f32, mv_f32 = _fopdt_tags(safe_val=5.0)
    cfg = ModbusConfig(transport="tcp", host=fopdt_modbus.host, port=fopdt_modbus.port)
    backend = ModbusBackend(cfg)

    # 1. Data Acquisition (2 channels: uint16 scaled + float32 ABCD + IIR filter)
    ts = 0.08
    b, a = sp_signal.butter(2, 2.0, btype="low", fs=1 / ts)
    daq = DataAcquisition(ts=ts, session_duration=8 * ts, plot_mode="no", save=True)
    daq.path = str(tmp_path / "daq")
    daq.data_acquisition_modbus(backend, [pv_u16, pv_f32], filter_coefs=(b, a))
    assert len(daq.data["PV_Process"]) >= 5
    assert len(daq.data_filtered["PV_Scaled"]) == len(daq.data["PV_Scaled"])
    meta = json.loads(next((tmp_path / "daq").rglob("timing.json")).read_text(encoding="utf-8"))
    assert meta["industrial"]["protocol"] == "modbus_tcp"

    # 2. Signal Generation + safe_stop=5.0%
    sg = SignalGeneration(
        data=np.array([20.0, 40.0, 60.0, 40.0]), ts=0.04, ao_min=0.0, ao_max=100.0, save=False
    )
    sg.signal_generation_modbus(backend, [mv_f32])
    assert len(sg.sent_data_history["MV_Valve"]) == 4

    # 3. Open-Loop Experiment
    ol = OpenLoopExperiment(
        ts=0.04, session_duration=0.4, step_time=0.12, step_min=10.0, step_max=55.0, save=True
    )
    ol.path = str(tmp_path / "ol")
    ol.open_loop_experiment_modbus(backend, [pv_f32], [mv_f32])
    assert max(ol.input["MV_Valve"]) >= 54.0

    # 4. System Identification
    sid = SystemIdentification(
        ts=0.04,
        session_duration=1.2,
        ao_min=10.0,
        ao_max=60.0,
        degree=1,
        out_lag=2,
        inp_lag=2,
        prbs_bits=5,
        var_tb=2,
        save=False,
    )
    sid.system_identification_modbus(backend, [pv_f32], [mv_f32])
    assert sid.identification_error is None and sid.acquired_model is not None
    assert len(sid.time_var) == len(sid.output_data["PV_Process"])
    assert len(sid.output_data["PV_Process"]) >= 20


def test_e2e_modbus_pid_lqr_ddc_benchmark_and_interlock(fopdt_modbus, two_tank_modbus, tmp_path):
    _, pv_f32, mv_f32 = _fopdt_tags(safe_val=0.0)
    backend = ModbusBackend(
        ModbusConfig(transport="tcp", host=fopdt_modbus.host, port=fopdt_modbus.port)
    )

    # 5. PID Control with bumpless transfer
    pid = PIDControl(Kp=1.0, Ki=0.5, Kd=0.0, setpoint=45.0, period=0.04)
    assert pid.pid_control_backend(backend, pv_f32, mv_f32, bumpless=True) is True
    try:
        steps = [pid.update_plot_backend() for _ in range(6)]
        assert all(0.0 <= s[3] <= 100.0 for s in steps)
    finally:
        assert "applied" in pid.close_backend()["MV_Valve"]

    # 6. LQR Control MIMO 2x2 using both ABCD and CDAB word-swapped float32 registers!
    ni_backend = ModbusBackend(
        ModbusConfig(transport="tcp", host=two_tank_modbus.host, port=two_tank_modbus.port)
    )
    pv1 = TagSpec(
        name="PV_Level1",
        address="ir:10",
        direction="input",
        unit="cm",
        metadata={"data_type": "float32", "word_order": "big"},
    )
    pv2 = TagSpec(
        name="PV_Level2",
        address="ir:12",
        direction="input",
        unit="cm",
        metadata={"data_type": "float32", "word_order": "little"},
    )
    mv1 = TagSpec(
        name="MV_Pump1",
        address="hr:10",
        direction="output",
        unit="%",
        min_eng=0.0,
        max_eng=100.0,
        metadata={"data_type": "float32", "word_order": "big"},
    )
    mv2 = TagSpec(
        name="MV_Pump2",
        address="hr:12",
        direction="output",
        unit="%",
        min_eng=0.0,
        max_eng=100.0,
        metadata={"data_type": "float32", "word_order": "little"},
    )
    lqr = LQRControl(ts=0.04, session_duration=0.3, plot_mode="no", save=False)
    lqr.A = np.array([[0.90, 0.0], [0.05, 0.90]])
    lqr.B = np.array([[0.10, 0.0], [0.0, 0.08]])
    lqr.C, lqr.D = np.eye(2), np.zeros((2, 2))
    lqr.Q, lqr.R = np.eye(2), np.eye(2) * 0.5
    lqr.lqr_control_modbus(
        ni_backend,
        [pv1, pv2],
        [mv1, mv2],
        x_eq=np.array([[10.0], [10.0]]),
        u_eq=np.array([[25.0], [15.0]]),
    )
    assert len(lqr.output_data["PV_Level2"]) >= 5

    # 7. Data-Driven Control (NCbT)
    ddc = DataDrivenControl(
        rho=[0.5, -0.2], beta=create_default_ncbt_basis()[:2], setpoint=40.0, period=0.04
    )
    assert ddc.data_driven_control_backend(backend, pv_f32, mv_f32, u0=15.0, y0=10.0) is True
    try:
        assert len([ddc.update_plot_backend() for _ in range(5)]) == 5
    finally:
        ddc.close_backend()

    # 8. Benchmark Modbus
    report = benchmark_modbus(backend, [pv_f32], [mv_f32], duration_s=0.3, period_s=0.03)
    assert report["protocol"] == "modbus_tcp"
    assert report["read_rtt_ms"]["p50"] >= 0.0

    # 9. Interlock trip via Discrete Input (FC02)
    trip_tag = TagSpec(
        name="Interlock_Trip", address="di:0", direction="input", metadata={"data_type": "bool"}
    )
    fopdt_modbus.trigger_interlock(True)
    try:
        daq = DataAcquisition(ts=0.04, session_duration=0.2, plot_mode="no", save=False)
        with pytest.raises(RuntimeError, match="interlock"):
            daq.data_acquisition_modbus(
                backend, [pv_f32], interlock=InterlockChecker(trip_tag, expected_ok_value=False)
            )
    finally:
        fopdt_modbus.trigger_interlock(False)


def test_scaled_mv_release_and_disable(fopdt_modbus):
    import time
    from dataclasses import replace

    b = ModbusBackend(ModbusConfig(port=fopdt_modbus.port))
    mv = TagSpec(
        "valve",
        "hr:0",
        "output",
        metadata={"data_type": "uint16"},
        scale=0.01,
        safe_stop=SafeStopPolicy(SafeStopMode.RELEASE_MODE, 2.5, "hr:20", 12),
    )
    sentinel = TagSpec("sentinel", "hr:21", "output", metadata={"data_type": "uint16"})
    with b:
        b.write_sync([TagSpec("enable", "coil:0", "output")], {"enable": 1})
        b.write_sync([sentinel], {"sentinel": 29})
        assert b.safe_stop([mv], {})["valve"].startswith("applied")
        time.sleep(0.1)
        assert b.read_sync([replace(sentinel, direction="input")]).values["sentinel"] == 29
        assert fopdt_modbus.plant.faults.disturbance == 0.12
        assert fopdt_modbus.plant.read_inputs()["MV_Valve"] == 2.5
        enable = TagSpec("enable", "coil:0", "output")
        b.write_sync([enable], {"enable": 0})
        b.write_sync([mv], {"valve": 5})
        time.sleep(0.1)
        assert fopdt_modbus.plant.read_inputs()["MV_Valve"] == 2.5
        b.write_sync([enable], {"enable": 1})
