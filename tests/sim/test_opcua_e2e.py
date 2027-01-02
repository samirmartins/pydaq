"""TDD E2E tests for all 7 core PYDAQ operations + benchmark over real OPC UA TCP."""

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
)
from pydaq.backends.opcua_backend import OpcUaBackend, OpcUaConfig
from pydaq.backends.runner import benchmark_industrial
from pydaq.data_acquisition import DataAcquisition
from pydaq.data_driven_control import DataDrivenControl
from pydaq.industrial_sim.opcua_server import OpcUaSimServer
from pydaq.lqr_control import LQRControl
from pydaq.open_loop_experiment import OpenLoopExperiment
from pydaq.pid_control import PIDControl
from pydaq.signal_generation import SignalGeneration
from pydaq.system_identification import SystemIdentification


@pytest.fixture(scope="module")
def fopdt_opcua():
    server = OpcUaSimServer(plant_name="fopdt", port=0, update_period_s=0.02, noise_std=0.0)
    server.start()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture(scope="module")
def two_tank_opcua():
    server = OpcUaSimServer(plant_name="two_tank", port=0, update_period_s=0.02, noise_std=0.0)
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _fopdt_tags(server: OpcUaSimServer, *, safe_val: float = 0.0):
    pv = TagSpec(
        name="PV_Process",
        address=server.node_ids["PV_Process"],
        direction="input",
        unit="%",
        min_eng=0.0,
        max_eng=120.0,
    )
    mv = TagSpec(
        name="MV_Valve",
        address=server.node_ids["MV_Valve"],
        direction="output",
        unit="%",
        min_eng=0.0,
        max_eng=100.0,
        safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=safe_val),
    )
    return pv, mv


def test_e2e_opcua_data_acquisition_raw_and_filtered(fopdt_opcua, tmp_path):
    pv, _ = _fopdt_tags(fopdt_opcua)
    backend = OpcUaBackend(OpcUaConfig(endpoint=fopdt_opcua.endpoint, request_timeout_s=5.0))
    ts = 0.1
    b, a = sp_signal.butter(2, 2.0, btype="low", fs=1 / ts)

    daq = DataAcquisition(ts=ts, session_duration=8 * ts, plot_mode="no", save=True)
    daq.path = str(tmp_path)
    daq.data_acquisition_opcua(backend, [pv], filter_coefs=(b, a))

    assert "PV_Process" in daq.data
    assert len(daq.data["PV_Process"]) >= 5
    assert "PV_Process" in daq.data_filtered
    timing_files = list(tmp_path.rglob("timing.json"))
    assert len(timing_files) == 1
    meta = json.loads(timing_files[0].read_text(encoding="utf-8"))
    assert meta["industrial"]["protocol"] == "opcua"


def test_e2e_opcua_signal_generation_and_safe_stop(fopdt_opcua, tmp_path):
    _, mv = _fopdt_tags(fopdt_opcua, safe_val=5.0)
    backend = OpcUaBackend(OpcUaConfig(endpoint=fopdt_opcua.endpoint, request_timeout_s=5.0))
    wave = np.array([10.0, 20.0, 30.0, 40.0, 50.0, 40.0])

    sg = SignalGeneration(data=wave, ts=0.04, ao_min=0.0, ao_max=100.0, plot_mode="no", save=True)
    sg.path = str(tmp_path)
    sg.signal_generation_opcua(backend, [mv])

    assert len(sg.sent_data_history["MV_Valve"]) == len(wave)
    with backend:
        mv_read = TagSpec(name="MV_Valve", address=mv.address, direction="input")
        after = backend.read_sync([mv_read]).values["MV_Valve"]
    assert math.isclose(after, 5.0, abs_tol=1e-2)


def test_e2e_opcua_open_loop_step_in_engineering_units(fopdt_opcua, tmp_path):
    pv, mv = _fopdt_tags(fopdt_opcua, safe_val=10.0)
    backend = OpcUaBackend(OpcUaConfig(endpoint=fopdt_opcua.endpoint, request_timeout_s=5.0))

    ol = OpenLoopExperiment(
        ts=0.05,
        session_duration=0.6,
        step_time=0.15,
        step_min=10.0,
        step_max=60.0,
        plot_mode="no",
        save=True,
    )
    ol.path = str(tmp_path)
    ol.open_loop_experiment_opcua(backend, [pv], [mv])

    assert len(ol.input["MV_Valve"]) >= 8
    assert len(ol.output["PV_Process"]) == len(ol.input["MV_Valve"])
    assert max(ol.input["MV_Valve"]) >= 59.0
    assert list(tmp_path.rglob("timing.json"))


def test_e2e_opcua_system_identification_identifies_model(fopdt_opcua, tmp_path):
    pv, mv = _fopdt_tags(fopdt_opcua, safe_val=0.0)
    backend = OpcUaBackend(OpcUaConfig(endpoint=fopdt_opcua.endpoint, request_timeout_s=5.0))

    sid = SystemIdentification(
        ts=0.05,
        session_duration=2.0,
        ao_min=10.0,
        ao_max=70.0,
        degree=1,
        out_lag=2,
        inp_lag=2,
        prbs_bits=5,
        var_tb=2,
        plot_mode="no",
        save=True,
    )
    sid.path = str(tmp_path)
    sid.system_identification_opcua(backend, [pv], [mv])
    assert sid.identification_error is None and sid.acquired_model is not None
    assert len(sid.time_var) == len(sid.output_data["PV_Process"])

    assert len(sid.output_data["PV_Process"]) >= 30
    assert list(tmp_path.rglob("timing.json"))


def test_e2e_opcua_pid_control_with_bumpless_transfer(fopdt_opcua):
    pv, mv = _fopdt_tags(fopdt_opcua, safe_val=0.0)
    backend = OpcUaBackend(OpcUaConfig(endpoint=fopdt_opcua.endpoint, request_timeout_s=5.0))

    # Pre-position actuator at 30% to verify bumpless initialization
    with backend:
        backend.pre_experiment([pv], [mv])
        backend.write_sync([mv], {"MV_Valve": 30.0})

    pid = PIDControl(Kp=1.2, Ki=0.6, Kd=0.0, setpoint=50.0, period=0.05)
    assert pid.pid_control_backend(backend, pv, mv, bumpless=True) is True
    try:
        assert pid.integral != 0.0  # initialized for bumpless start from 30%
        readings = [pid.update_plot_backend() for _ in range(10)]
        assert len(readings) == 10
        assert all(0.0 <= r[3] <= 100.0 for r in readings)
    finally:
        outcomes = pid.close_backend()
        assert "applied" in outcomes["MV_Valve"]


def test_e2e_opcua_lqr_control_mimo_with_operating_point(two_tank_opcua, tmp_path):
    pv1 = TagSpec(
        name="PV_Level1", address=two_tank_opcua.node_ids["PV_Level1"], direction="input", unit="cm"
    )
    pv2 = TagSpec(
        name="PV_Level2", address=two_tank_opcua.node_ids["PV_Level2"], direction="input", unit="cm"
    )
    mv1 = TagSpec(
        name="MV_Pump1",
        address=two_tank_opcua.node_ids["MV_Pump1"],
        direction="output",
        unit="%",
        min_eng=0.0,
        max_eng=100.0,
        safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=0.0),
    )
    mv2 = TagSpec(
        name="MV_Pump2",
        address=two_tank_opcua.node_ids["MV_Pump2"],
        direction="output",
        unit="%",
        min_eng=0.0,
        max_eng=100.0,
        safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=0.0),
    )
    backend = OpcUaBackend(OpcUaConfig(endpoint=two_tank_opcua.endpoint, request_timeout_s=5.0))

    lqr = LQRControl(ts=0.05, session_duration=0.4, plot_mode="no", save=True)
    lqr.path = str(tmp_path)
    lqr.A = np.array([[0.90, 0.0], [0.05, 0.90]])
    lqr.B = np.array([[0.10, 0.0], [0.0, 0.08]])
    lqr.C = np.eye(2)
    lqr.D = np.zeros((2, 2))
    lqr.Q = np.eye(2)
    lqr.R = np.eye(2) * 0.5
    lqr.lqr_control_opcua(
        backend,
        [pv1, pv2],
        [mv1, mv2],
        x_eq=np.array([[10.0], [10.0]]),
        u_eq=np.array([[30.0], [20.0]]),
    )
    assert len(lqr.output_data["PV_Level1"]) >= 5
    assert len(lqr.input_data["MV_Pump1"]) == len(lqr.output_data["PV_Level1"])


def test_e2e_opcua_ddc_and_interlock_trip(fopdt_opcua):
    from pydaq.data_driven_control import create_default_ncbt_basis

    pv, mv = _fopdt_tags(fopdt_opcua, safe_val=0.0)
    backend = OpcUaBackend(OpcUaConfig(endpoint=fopdt_opcua.endpoint, request_timeout_s=5.0))

    ddc = DataDrivenControl(
        rho=[0.6, -0.2], beta=create_default_ncbt_basis()[:2], setpoint=40.0, period=0.05
    )
    assert ddc.data_driven_control_backend(backend, pv, mv, u0=20.0, y0=10.0) is True
    try:
        steps = [ddc.update_plot_backend() for _ in range(6)]
        assert len(steps) == 6
        assert all(0.0 <= s[3] <= 100.0 for s in steps)
    finally:
        outcomes = ddc.close_backend()
        assert "applied" in outcomes["MV_Valve"]

    # Interlock trip check during acquisition
    trip_tag = TagSpec(
        name="Interlock_Trip",
        address=fopdt_opcua.node_ids["Interlock_Trip"],
        direction="input",
    )
    fopdt_opcua.trigger_interlock(True)
    try:
        daq = DataAcquisition(ts=0.05, session_duration=0.3, plot_mode="no", save=False)
        with pytest.raises(RuntimeError, match="interlock"):
            daq.data_acquisition_opcua(
                backend, [pv], interlock=InterlockChecker(trip_tag, expected_ok_value=False)
            )
    finally:
        fopdt_opcua.trigger_interlock(False)


def test_e2e_opcua_industrial_benchmark_estimates_macrocycle():
    server = OpcUaSimServer(
        plant_name="fopdt", port=0, update_period_s=0.02, macrocycle_s=0.15, noise_std=0.0
    )
    server.start()
    try:
        pv, mv = _fopdt_tags(server, safe_val=0.0)
        backend = OpcUaBackend(OpcUaConfig(endpoint=server.endpoint, request_timeout_s=5.0))
        report = benchmark_industrial(backend, [pv], [mv], duration_s=0.5, period_s=0.03)
        assert report["protocol"] == "opcua"
        assert report["read_rtt_ms"]["p50"] >= 0.0
        assert report["control_rtt_ms"]["p50"] >= 0.0
        assert report["estimated_macrocycle_s"] is not None
        assert report["recommended_min_ts_s"] >= 0.1
    finally:
        server.stop()
