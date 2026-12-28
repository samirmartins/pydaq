"""Progressive field validation for Modbus TCP/RTU plants (e.g. Smar DF63/DFI302).

Run manually against a live Modbus device (NEVER run in CI):
    PYDAQ_MODBUS_HOST="192.168.0.10" \
    PYDAQ_MODBUS_PORT="502" \
    PYDAQ_MODBUS_PV_ADDR="ir:10" \
    PYDAQ_MODBUS_MV_ADDR="hr:10" \
    pytest -m fieldbus tests/hardware/test_fieldbus_modbus.py -v -s

Progressive safety gates:
  - Gate A (Read-Only): runs by default whenever PYDAQ_MODBUS_HOST is set.
  - Gate B (Safe Open-Loop): requires PYDAQ_FIELDBUS_ALLOW_WRITE=1.
  - Gate C (Closed-Loop PID/LQR/DDC): requires PYDAQ_FIELDBUS_ALLOW_CLOSED_LOOP=1.
"""

from __future__ import annotations

import math
import os
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from pydaq.backends import (
    InterlockChecker,
    SafeStopMode,
    SafeStopPolicy,
    TagSpec,
    benchmark_modbus,
)
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from pydaq.data_acquisition import DataAcquisition
from pydaq.data_driven_control import DataDrivenControl, create_default_ncbt_basis
from pydaq.lqr_control import LQRControl
from pydaq.open_loop_experiment import OpenLoopExperiment
from pydaq.pid_control import PIDControl
from pydaq.system_identification import SystemIdentification
from pydaq.utils.timing import precise_sleep_until

pytestmark = pytest.mark.fieldbus


def run_modbus_gate_a(
    backend: ModbusBackend,
    pv_tag: TagSpec,
    *,
    save_dir: Path,
    duration_s: float = 2.0,
    ts_s: float = 0.2,
) -> dict[str, Any]:
    """Gate A (Read-Only): verify live finite read, benchmark RTT, and acquire PV."""
    with backend:
        reading = backend.read_sync([pv_tag])
        assert math.isfinite(reading.values[pv_tag.name])

        bench = benchmark_modbus(
            backend,
            [pv_tag],
            duration_s=min(duration_s, 1.0),
            period_s=ts_s,
            test_write=False,
        )

        daq = DataAcquisition(ts=ts_s, session_duration=duration_s, plot_mode="no", save=True)
        daq.path = str(save_dir)
        daq.data_acquisition_modbus(backend, [pv_tag])
        assert len(daq.data[pv_tag.name]) >= 2
        assert list(save_dir.rglob("timing.json"))
        return {"benchmark": bench, "samples": len(daq.data[pv_tag.name])}


def run_modbus_gate_b(
    backend: ModbusBackend,
    pv_tag: TagSpec,
    mv_tag: TagSpec,
    *,
    save_dir: Path,
    delta_eng: float = 5.0,
    ts_s: float = 0.2,
    step_duration_s: float = 2.0,
    id_duration_s: float = 3.0,
    interlock: InterlockChecker | None = None,
) -> dict[str, Any]:
    """Gate B (Safe Open-Loop): confined step + gentle PRBS with guaranteed SafeStop."""
    with backend:
        u0 = backend.pre_experiment([pv_tag], [mv_tag]).get(mv_tag.name, mv_tag.min_eng or 0.0)
        if mv_tag.min_eng is None or mv_tag.max_eng is None:
            raise ValueError("Explicit actuator bounds are required")
        u0 = min(mv_tag.max_eng, max(mv_tag.min_eng, u0))
        lo = max(mv_tag.min_eng if mv_tag.min_eng is not None else 0.0, u0 - delta_eng)
        hi = min(mv_tag.max_eng if mv_tag.max_eng is not None else 100.0, u0 + delta_eng)
        safe_mv = TagSpec(
            name=mv_tag.name,
            address=mv_tag.address,
            direction="output",
            unit=mv_tag.unit,
            scale=mv_tag.scale,
            offset=mv_tag.offset,
            min_eng=lo,
            max_eng=hi,
            max_slew_rate=mv_tag.max_slew_rate or max(delta_eng * 2.0, 5.0),
            safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=u0),
            metadata=dict(mv_tag.metadata),
        )

        ol = OpenLoopExperiment(
            ts=ts_s,
            session_duration=step_duration_s,
            step_time=step_duration_s * 0.3,
            step_min=u0,
            step_max=hi if hi > u0 else lo,
            plot_mode="no",
            save=True,
        )
        ol.path = str(save_dir / "gate_b_step")
        ol.open_loop_experiment_modbus(backend, [pv_tag], [safe_mv], interlock=interlock)

        sid = SystemIdentification(
            ts=ts_s,
            session_duration=id_duration_s,
            ao_min=lo,
            ao_max=hi,
            degree=1,
            out_lag=2,
            inp_lag=2,
            prbs_bits=5,
            var_tb=2,
            plot_mode="no",
            save=True,
        )
        sid.path = str(save_dir / "gate_b_sysid")
        sid.system_identification_modbus(backend, [pv_tag], [safe_mv], interlock=interlock)
        return {
            "u0": u0,
            "step_samples": len(ol.output[pv_tag.name]),
            "sysid_samples": len(sid.output_data[pv_tag.name]),
        }


def run_modbus_gate_c(
    backend: ModbusBackend,
    pv_tag: TagSpec,
    mv_tag: TagSpec,
    *,
    save_dir: Path,
    sp_delta: float = 2.0,
    ts_s: float = 0.2,
    n_steps: int = 8,
    interlock: InterlockChecker | None = None,
) -> dict[str, Any]:
    """Gate C (Closed-Loop): bumpless PID, LQR around (x_eq, u_eq), and DDC/NCbT."""
    with backend:
        y0 = backend.read_sync([pv_tag]).values[pv_tag.name]
        u0 = backend.pre_experiment([pv_tag], [mv_tag]).get(mv_tag.name, mv_tag.min_eng or 0.0)
        safe_mv = TagSpec(
            name=mv_tag.name,
            address=mv_tag.address,
            direction="output",
            unit=mv_tag.unit,
            scale=mv_tag.scale,
            offset=mv_tag.offset,
            min_eng=mv_tag.min_eng if mv_tag.min_eng is not None else 0.0,
            max_eng=mv_tag.max_eng if mv_tag.max_eng is not None else 100.0,
            max_slew_rate=mv_tag.max_slew_rate or 10.0,
            safe_stop=SafeStopPolicy(mode=SafeStopMode.SAFE_VALUE, safe_value=u0),
            metadata=dict(mv_tag.metadata),
        )

        pid = PIDControl(Kp=0.8, Ki=0.2, Kd=0.0, setpoint=y0 + sp_delta, period=ts_s)
        assert pid.pid_control_backend(backend, pv_tag, safe_mv, bumpless=True, interlock=interlock)
        try:
            pid_steps = []
            started = time.perf_counter()
            for k in range(n_steps):
                precise_sleep_until(started + k * ts_s)
                pid_steps.append(pid.update_plot_backend())
        finally:
            pid_stop = pid.close_backend()

        lqr = LQRControl(ts=ts_s, session_duration=ts_s * n_steps, plot_mode="no", save=True)
        lqr.path = str(save_dir / "gate_c_lqr")
        lqr.A = np.array([[0.9]])
        lqr.B = np.array([[0.1]])
        lqr.C = np.array([[1.0]])
        lqr.D = np.array([[0.0]])
        lqr.Q = np.array([[1.0]])
        lqr.R = np.array([[1.0]])
        lqr.lqr_control_modbus(
            backend,
            [pv_tag],
            [safe_mv],
            x_eq=np.array([[y0 + sp_delta]]),
            u_eq=np.array([[u0]]),
            interlock=interlock,
        )

        ddc = DataDrivenControl(
            rho=[0.5, -0.15],
            beta=create_default_ncbt_basis()[:2],
            setpoint=y0 + sp_delta,
            period=ts_s,
        )
        assert ddc.data_driven_control_backend(
            backend, pv_tag, safe_mv, u0=u0, y0=y0, interlock=interlock
        )
        try:
            ddc_steps = []
            started = time.perf_counter()
            for k in range(n_steps):
                precise_sleep_until(started + k * ts_s)
                ddc_steps.append(ddc.update_plot_backend())
        finally:
            ddc_stop = ddc.close_backend()

        return {
            "pid_steps": len(pid_steps),
            "pid_stop": pid_stop,
            "lqr_samples": len(lqr.output_data[pv_tag.name]),
            "ddc_steps": len(ddc_steps),
            "ddc_stop": ddc_stop,
        }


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


def test_fieldbus_modbus_gate_a_readonly(tmp_path):
    backend, pv, _ = _env_modbus_backend_and_tags()
    res = run_modbus_gate_a(
        backend,
        pv,
        save_dir=tmp_path,
        duration_s=float(os.environ.get("PYDAQ_MODBUS_GATE_A_DURATION", "10.0")),
        ts_s=float(os.environ.get("PYDAQ_MODBUS_TS", "0.5")),
    )
    assert res["samples"] >= 5


def test_fieldbus_modbus_gate_b_safe_open_loop(tmp_path):
    if os.environ.get("PYDAQ_FIELDBUS_ALLOW_WRITE") != "1":
        pytest.skip("Gate B requires explicit PYDAQ_FIELDBUS_ALLOW_WRITE=1 opt-in.")
    backend, pv, mv = _env_modbus_backend_and_tags()
    if mv is None:
        pytest.skip("Set PYDAQ_MODBUS_MV_ADDR to run Gate B.")
    res = run_modbus_gate_b(
        backend,
        pv,
        mv,
        save_dir=tmp_path,
        delta_eng=float(os.environ.get("PYDAQ_MODBUS_GATE_B_DELTA", "5.0")),
        ts_s=float(os.environ.get("PYDAQ_MODBUS_TS", "0.5")),
    )
    assert res["step_samples"] >= 4


def test_fieldbus_modbus_gate_c_closed_loop(tmp_path):
    if os.environ.get("PYDAQ_FIELDBUS_ALLOW_CLOSED_LOOP") != "1":
        pytest.skip("Gate C requires explicit PYDAQ_FIELDBUS_ALLOW_CLOSED_LOOP=1 opt-in.")
    backend, pv, mv = _env_modbus_backend_and_tags()
    if mv is None:
        pytest.skip("Set PYDAQ_MODBUS_MV_ADDR to run Gate C.")
    res = run_modbus_gate_c(
        backend,
        pv,
        mv,
        save_dir=tmp_path,
        ts_s=float(os.environ.get("PYDAQ_MODBUS_TS", "0.5")),
    )
    assert res["pid_steps"] >= 5
