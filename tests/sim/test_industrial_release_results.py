"""Result-oriented E2E gates on real local protocol servers, never physical devices."""

import time

import numpy as np
import pytest
from scipy.signal import cont2discrete

from pydaq.backends import SafeStopMode, SafeStopPolicy, TagSpec
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from pydaq.backends.opcua_backend import OpcUaBackend, OpcUaConfig
from pydaq.data_driven_control import DataDrivenControl, create_default_ncbt_basis
from pydaq.industrial_sim.modbus_server import ModbusTcpSimServer
from pydaq.industrial_sim.opcua_server import OpcUaSimServer
from pydaq.lqr_control import LQRControl
from pydaq.pid_control import PIDControl
from pydaq.system_identification import SystemIdentification
from pydaq.utils.timing import precise_sleep_until


def connect(protocol, sim):
    if protocol == "opcua":
        return OpcUaBackend(OpcUaConfig(sim.endpoint))
    return ModbusBackend(ModbusConfig(host=sim.host, port=sim.port))


def tags(protocol, sim, pv_names, mv_names, *, safe=0):
    inputs, outputs = [], []
    for names, kind, specs, dest in (
        (pv_names, "input", sim.plant.output_specs, inputs),
        (mv_names, "output", sim.plant.input_specs, outputs),
    ):
        for i, name in enumerate(names):
            unit, lo, hi = specs[name]
            area = "ir" if kind == "input" else "hr"
            address = sim.node_ids[name] if protocol == "opcua" else f"{area}:{10 + 2 * i}"
            dest.append(
                TagSpec(
                    name,
                    address,
                    kind,
                    unit=unit,
                    min_eng=lo,
                    max_eng=hi,
                    metadata={"word_order": "little" if i else "big", "data_type": "float32"},
                    safe_stop=SafeStopPolicy(SafeStopMode.SAFE_VALUE, safe)
                    if kind == "output"
                    else SafeStopPolicy(),
                )
            )
    return inputs, outputs


def paced_control(controller, n=50):
    readings = []
    start = time.perf_counter()
    for k in range(n):
        readings.append(controller.update_plot_backend())
        precise_sleep_until(start + (k + 1) * controller.period)
    return np.asarray(readings)


@pytest.mark.parametrize("protocol", ["opcua", "modbus"])
def test_measured_arx_narx_pid_and_ncbt_converge(protocol, qtbot):
    cls = OpcUaSimServer if protocol == "opcua" else ModbusTcpSimServer
    sim = cls(plant_name="fopdt", update_period_s=0.01)
    # Shorter simulated time constant keeps the real wire-protocol test bounded.
    sim.plant.tau, sim.plant.dead_time = 0.18, 0.02
    sim.start()
    try:
        b = connect(protocol, sim)
        pv, mv = tags(protocol, sim, ["PV_Process"], ["MV_Valve"], safe=20)
        with b:
            b.pre_experiment(pv, mv)
            b.write_sync(mv, {mv[0].name: 20})
            time.sleep(1)
            y0 = b.read_sync(pv).values[pv[0].name]
            assert y0 > 15
            sid = SystemIdentification(
                ts=0.05,
                session_duration=3.5,
                ao_min=20,
                ao_max=40,
                degree=1,
                out_lag=2,
                inp_lag=3,
                prbs_bits=5,
                var_tb=2,
                plot_mode="no",
                save=False,
            )
            sid.system_identification_backend(b, pv, mv)
            assert sid.identification_error is None and sid.acquired_model is not None
            assert sid._fit_record(sid.identification_record).rrse < 0.35
            sid.degree = 2
            assert sid._fit_record(sid.identification_record).rrse < 0.45
            time.sleep(0.6)
            pid = PIDControl(Kp=0.9, Ki=3, Kd=0, setpoint=32, period=0.05)
            pid.pid_control_backend(b, pv[0], mv[0])
            try:
                steps = paced_control(pid)
                assert abs(steps[0, 3] - 20) < 3
                assert abs(steps[-1, 0] - 32) < 1
                assert np.all((steps[:, 3] >= 0) & (steps[:, 3] <= 100))
            finally:
                assert "applied" in pid.close_backend()[mv[0].name]
            time.sleep(0.6)
            beta = create_default_ncbt_basis()[:2]
            ddc = DataDrivenControl(beta=beta, setpoint=32, period=0.05)
            rho = ddc.tune_ncbt_open_loop(
                np.array(sid.inp_read) - 20,
                np.array(sid.out_read) - y0,
                [0, 0.2],
                [1, -0.8],
                0.05,
                sid.time_var,
                5,
                beta,
            )
            assert rho.shape == (2,) and np.all(np.isfinite(rho))
            ddc.data_driven_control_backend(b, pv[0], mv[0], u0=20, y0=y0)
            try:
                steps = paced_control(ddc)
                assert abs(steps[-1, 0] - 32) < 1
                assert abs(steps[-1, 1]) < 1
                assert np.all((steps[:, 3] >= 0) & (steps[:, 3] <= 100))
            finally:
                assert "applied" in ddc.close_backend()[mv[0].name]
    finally:
        sim.stop()


@pytest.mark.parametrize("protocol", ["opcua", "modbus"])
def test_mimo_lqr_converges_to_nonzero_operating_point(protocol):
    cls = OpcUaSimServer if protocol == "opcua" else ModbusTcpSimServer
    sim = cls(plant_name="two_tank", update_period_s=0.01)
    sim.plant._h1, sim.plant._h2 = 0.5, 1.2  # Initialize only the simulated plant.
    sim.start()
    try:
        b = connect(protocol, sim)
        pv, mv = tags(protocol, sim, ["PV_Level1", "PV_Level2"], ["MV_Pump1", "MV_Pump2"])
        ts = 0.05
        eq = np.array([1.0, 2.25])
        u_eq = np.array([1.4 / 0.12, (1.2 * 1.5 - 1.4) / 0.08])
        a = np.array([[-0.7, 0], [0.7, -0.4]])
        b_c = np.diag([0.12, 0.08])
        A, B, C, D, _ = cont2discrete((a, b_c, np.eye(2), np.zeros((2, 2))), ts)
        ctr = LQRControl(ts=ts, session_duration=3.0, save=False, plot_mode="no")
        ctr.A, ctr.B, ctr.C, ctr.D = A, B, C, D
        ctr.Q, ctr.R = np.eye(2) * 50, np.eye(2) * 0.05
        ctr.lqr_control_backend(b, pv, mv, x_eq=eq, u_eq=u_eq)
        tracking = np.column_stack(list(ctr.state_h.values()))
        assert np.linalg.norm(tracking[-1] - eq) < 0.2
        assert np.linalg.norm(tracking[-1] - eq) < np.linalg.norm(tracking[0] - eq)
        assert ctr.industrial_timing.safe_stop_results
    finally:
        sim.stop()


@pytest.mark.parametrize("protocol", ["opcua", "modbus"])
def test_automatic_prbs_uses_actual_industrial_step(protocol, qtbot):
    cls = OpcUaSimServer if protocol == "opcua" else ModbusTcpSimServer
    sim = cls(plant_name="fopdt", update_period_s=0.01)
    sim.plant.tau, sim.plant.dead_time = 0.18, 0.02
    sim.start()
    try:
        b = connect(protocol, sim)
        pv, mv = tags(protocol, sim, ["PV_Process"], ["MV_Valve"])
        sid = SystemIdentification(
            ts=0.05,
            session_duration=6,
            ao_min=10,
            ao_max=40,
            degree=1,
            out_lag=2,
            inp_lag=3,
            automatic_prbs=True,
            plot_mode="no",
            save=False,
        )
        sid.show_step_progress = False
        assert sid.system_identification_backend(b, pv, mv)
        assert sid.identification_error is None
        assert sid.prbs_selection.source == "Automatic step"
        assert 0.08 < sid.prbs_selection.estimate.tau < 0.40
        assert sid.prbs_design.samples >= 30
        assert sid._fit_record(sid.identification_record).rrse < 0.45
        assert sid.industrial_timing.safe_stop_results
    finally:
        sim.stop()
