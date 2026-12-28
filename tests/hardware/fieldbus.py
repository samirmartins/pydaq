"""Common acceptance checks for the two field protocols and their loopback tests."""

import json
import math
import os
import time
from dataclasses import replace

import numpy as np
import pytest

from pydaq.backends import (
    InterlockChecker,
    QualityCode,
    SafeStopMode,
    SafeStopPolicy,
    TagSpec,
    benchmark_industrial,
)
from pydaq.data_acquisition import DataAcquisition
from pydaq.data_driven_control import DataDrivenControl, create_default_ncbt_basis
from pydaq.lqr_control import LQRControl
from pydaq.open_loop_experiment import OpenLoopExperiment
from pydaq.pid_control import PIDControl
from pydaq.system_identification import SystemIdentification
from pydaq.utils.timing import precise_sleep_until, sample_count


def measured(backend, tag):
    reading = backend.read_sync([replace(tag, direction="input")])
    assert reading.qualities[tag.name] == QualityCode.GOOD
    value = reading.values[tag.name]
    assert math.isfinite(value)
    return value


def check_stop(backend, mv, outcomes, tolerance):
    assert outcomes.get(mv.name, "").startswith("applied:"), f"Failed safe stop: {outcomes}"
    actual = measured(backend, mv)
    assert abs(actual - mv.safe_stop.safe_value) <= tolerance, f"MV readback mismatch: {actual}"


def check_tracking(values, target, tolerance):
    tail = np.asarray(values)[-max(3, len(values) // 5) :]
    assert len(tail) >= 3 and np.isfinite(values).all()
    error = np.max(np.abs(tail - target))
    assert error <= tolerance, f"Unstable tracking: peak final error {error} > {tolerance}"


def check_model(sid, limit):
    assert sid.acquired_model is not None and not sid.identification_error, (
        f"Invalid ARX model: {sid.identification_error}"
    )
    rrse = sid._fit_record(sid.identification_record).rrse
    assert 0 <= rrse <= limit, f"ARX RRSE {rrse} exceeds {limit}"
    return rrse


def check_run(backend, mv, operation, commands, ts_s, tolerance):
    timing = operation.industrial_timing
    check_stop(backend, mv, timing.safe_stop_results, tolerance)
    assert not timing.error and not timing.quality_counts["bad"]
    assert not timing.quality_counts["disconnected"]
    assert not getattr(operation, "save_errors", [])
    assert len(commands) and np.isfinite(commands).all()
    assert mv.min_eng <= min(commands) <= max(commands) <= mv.max_eng
    changes = np.diff(commands, prepend=mv.safe_stop.safe_value)
    assert np.max(np.abs(changes)) <= mv.max_slew_rate * ts_s + 1e-9, "MV slew exceeded"


def gate_a(backend, pv, *, save_dir, duration_s, ts_s):
    with backend:
        if backend.capabilities().supports_browse:
            assert backend.browse(max_depth=1)
            backend.inspect_tag(pv.address)
        measured(backend, pv)
        bench = benchmark_industrial(
            backend,
            [pv],
            duration_s=min(duration_s, 5.0),
            period_s=min(ts_s, 0.05),
            test_write=False,
        )
        assert math.isfinite(bench["read_rtt_ms"]["p99"])
        macrocycle = bench["estimated_macrocycle_s"]
        if macrocycle is not None:
            assert ts_s >= macrocycle * 0.99, "Sampling faster than source updates"
        daq = DataAcquisition(ts=ts_s, session_duration=duration_s, plot_mode="no", save=True)
        daq.path = str(save_dir)
        daq.data_acquisition_backend(backend, [pv])
        values = daq.data[pv.name]
        assert len(values) == sample_count(duration_s, ts_s) and np.isfinite(values).all()
        assert not daq.save_errors
        folder = daq.saved_path
        np.testing.assert_allclose(np.loadtxt(folder / "data.dat"), values)
        assert np.loadtxt(folder / "time.dat").size == len(values)
        report = json.loads((folder / "timing.json").read_text(encoding="utf-8"))
        assert report["complete"] and report["valid"]
        assert not report["industrial"]["quality_counts"]["bad"]
        assert report["industrial"]["stale_ratio"] <= 0.25
        return {"benchmark": bench, "samples": len(values)}


def confined_output(backend, mv, delta_eng):
    u0 = measured(backend, mv)
    assert mv.min_eng <= u0 <= mv.max_eng, "Initial MV outside approved limits"
    assert math.isfinite(delta_eng) and delta_eng > 0 and mv.max_slew_rate
    return replace(
        mv,
        min_eng=max(mv.min_eng, u0 - delta_eng),
        max_eng=min(mv.max_eng, u0 + delta_eng),
        safe_stop=SafeStopPolicy(SafeStopMode.SAFE_VALUE, u0),
    )


def gate_b(
    backend,
    pv,
    mv,
    *,
    save_dir,
    delta_eng,
    ts_s,
    step_duration_s,
    id_duration_s,
    tolerance,
    rrse_limit,
    interlock=None,
):
    with backend:
        safe = confined_output(backend, mv, delta_eng)
        u0 = safe.safe_stop.safe_value
        step = OpenLoopExperiment(
            ts=ts_s,
            session_duration=step_duration_s,
            step_time=step_duration_s * 0.3,
            step_min=u0,
            step_max=safe.max_eng if safe.max_eng > u0 else safe.min_eng,
            plot_mode="no",
            save=True,
        )
        step.path = str(save_dir / "gate_b_step")
        step.open_loop_experiment_backend(backend, [pv], [safe], interlock=interlock)
        check_run(backend, safe, step, step.input[mv.name], ts_s, tolerance)
        assert np.ptp(step.input[mv.name]) > 0
        sid = SystemIdentification(
            ts=ts_s,
            session_duration=id_duration_s,
            ao_min=safe.min_eng,
            ao_max=safe.max_eng,
            degree=1,
            out_lag=2,
            inp_lag=2,
            prbs_bits=5,
            var_tb=2,
            plot_mode="no",
            save=True,
        )
        sid.path = str(save_dir / "gate_b_sysid")
        sid.system_identification_backend(backend, [pv], [safe], interlock=interlock)
        check_run(backend, safe, sid, sid.input_data[mv.name], ts_s, tolerance)
        assert np.ptp(sid.input_data[mv.name]) > 0 and np.ptp(sid.output_data[pv.name]) > 0
        return {
            "u0": u0,
            "step_samples": len(step.output[pv.name]),
            "sysid_samples": len(sid.output_data[pv.name]),
            "rrse": check_model(sid, rrse_limit),
        }


def run_interactive(controller, backend, mv, n_steps, tolerance, tracking):
    rows = []
    try:
        started = time.perf_counter()
        for k in range(n_steps):
            precise_sleep_until(started + k * controller.period)
            rows.append(controller.update_plot_backend())
    finally:
        controller.close_backend()
    samples = np.asarray(rows)
    check_run(backend, mv, controller, samples[:, 3], controller.period, tolerance)
    check_tracking(samples[:, 0], controller.setpoint, tracking)
    return len(rows)


def gate_c(
    backend,
    pv,
    mv,
    *,
    save_dir,
    ts_s,
    n_steps,
    interlock,
    sp_delta,
    delta_eng,
    tolerance,
    tracking,
    pid_gains,
    lqr_abqr,
    rho,
    settle_s,
):
    assert interlock is not None, "Gate C requires an active interlock"
    assert n_steps >= 5 and 0 < tracking < abs(sp_delta)
    kp, ki, kd = pid_gains
    a, b, q, r = lqr_abqr
    assert b != 0 and q > 0 and r > 0 and len(rho) == 2
    assert np.isfinite([*pid_gains, *lqr_abqr, *rho, sp_delta, settle_s]).all() and settle_s >= 0
    with backend:
        interlock.verify(backend.read_sync([interlock.tag]))
        safe = confined_output(backend, mv, delta_eng)
        u0 = safe.safe_stop.safe_value
        u_eq = u0 + (1 - a) * sp_delta / b
        assert safe.min_eng <= u_eq <= safe.max_eng, "Unreachable LQR equilibrium"
        time.sleep(settle_s)
        y0 = measured(backend, pv)
        target = y0 + sp_delta
        pid = PIDControl(Kp=kp, Ki=ki, Kd=kd, setpoint=target, period=ts_s)
        assert pid.pid_control_backend(backend, pv, safe, bumpless=True, interlock=interlock)
        pid_steps = run_interactive(pid, backend, safe, n_steps, tolerance, tracking)

        time.sleep(settle_s)
        assert abs(measured(backend, pv) - y0) <= tracking, "PV has not settled before LQR"
        lqr = LQRControl(ts=ts_s, session_duration=ts_s * (n_steps - 1), plot_mode="no", save=True)
        lqr.path = str(save_dir / "gate_c_lqr")
        lqr.A, lqr.B, lqr.C, lqr.D, lqr.Q, lqr.R = [np.array([[v]]) for v in (a, b, 1.0, 0.0, q, r)]
        lqr.lqr_control_backend(
            backend,
            [pv],
            [safe],
            x_eq=np.array([[target]]),
            u_eq=np.array([[u_eq]]),
            interlock=interlock,
        )
        check_run(backend, safe, lqr, lqr.input_h[mv.name], ts_s, tolerance)
        assert len(lqr.output_data[pv.name]) == sample_count(lqr.session_duration, ts_s)
        check_tracking(lqr.output_data[pv.name], target, tracking)

        time.sleep(settle_s)
        assert abs(measured(backend, pv) - y0) <= tracking, "PV has not settled before DDC"
        ddc = DataDrivenControl(
            rho=rho, beta=create_default_ncbt_basis()[:2], setpoint=target, period=ts_s
        )
        assert ddc.data_driven_control_backend(backend, pv, safe, u0=u0, y0=y0, interlock=interlock)
        ddc_steps = run_interactive(ddc, backend, safe, n_steps, tolerance, tracking)
        return {
            "pid_steps": pid_steps,
            "lqr_samples": len(lqr.output_data[pv.name]),
            "ddc_steps": ddc_steps,
        }


def field_interlock(prefix):
    address = os.getenv(prefix + "INTERLOCK")
    if not address:
        return None
    expected = json.loads(os.environ[prefix + "INTERLOCK_OK"])
    assert isinstance(expected, (bool, int, float, str)) and expected != ""
    metadata = {}
    if prefix == "PYDAQ_MODBUS_":
        assert isinstance(expected, bool) and address.startswith(("di:", "coil:"))
        metadata["data_type"] = "bool"
    return InterlockChecker(TagSpec("Interlock", address, "input", metadata=metadata), expected)


def live_gate(stage, prefix, factory, passed, folder):
    """Only advance after the preceding test passed in this module invocation."""
    if not __debug__:
        pytest.fail("Field acceptance requires enabled Python assertions")
    if stage in ("B", "C") and os.getenv("PYDAQ_FIELDBUS_ALLOW_WRITE") != "1":
        pytest.skip("Writing requires PYDAQ_FIELDBUS_ALLOW_WRITE=1")
    if stage == "C" and os.getenv("PYDAQ_FIELDBUS_ALLOW_CLOSED_LOOP") != "1":
        pytest.skip("Closed loop requires PYDAQ_FIELDBUS_ALLOW_CLOSED_LOOP=1")
    assert stage == "A" or passed == ("A" if stage == "B" else "B"), "Run gates in order"
    interlock = field_interlock(prefix) if stage != "A" else None
    if stage == "C":
        assert interlock is not None, "Gate C requires an active interlock"
    backend, pv, mv = factory()
    ts = float(os.getenv(prefix + "TS", "0.5"))
    assert math.isfinite(ts) and ts > 0
    if stage == "A":
        duration = float(os.getenv(prefix + "GATE_A_DURATION", "60"))
        assert math.isfinite(duration) and duration >= 60 and duration >= 4 * ts
        result = gate_a(backend, pv, save_dir=folder, duration_s=duration, ts_s=ts)
        bench = result["benchmark"]
        if prefix == "PYDAQ_OPCUA_":
            assert bench["estimated_macrocycle_s"] is not None, "Unresolved OPC UA source period"
        print(
            "Read RTT (ms)", bench["read_rtt_ms"], "Macrocycle (s)", bench["estimated_macrocycle_s"]
        )
        return
    assert mv is not None, "Configure the MV address before enabling writes"
    for key in ("MV_MIN", "MV_MAX", "MV_SLEW"):
        assert prefix + key in os.environ, f"Explicit {prefix}{key} required"
    tolerance = float(os.environ[prefix + "MV_TOLERANCE"])
    assert 0 <= tolerance < min(mv.max_slew_rate * ts, float(os.environ[prefix + "GATE_B_DELTA"]))
    options = dict(
        save_dir=folder,
        ts_s=ts,
        delta_eng=float(os.environ[prefix + "GATE_B_DELTA"]),
        tolerance=tolerance,
        interlock=interlock,
    )
    if stage == "B":
        limit = float(os.getenv(prefix + "MAX_RRSE", "0.35"))
        assert 0 < limit < 1
        result = gate_b(
            backend,
            pv,
            mv,
            step_duration_s=20 * ts,
            id_duration_s=80 * ts,
            rrse_limit=limit,
            **options,
        )
        print("ARX RRSE", result["rrse"])
        return
    gate_c(
        backend,
        pv,
        mv,
        n_steps=int(os.environ[prefix + "STEPS"]),
        sp_delta=float(os.environ[prefix + "SP_DELTA"]),
        tracking=float(os.environ[prefix + "PV_TOLERANCE"]),
        settle_s=float(os.environ[prefix + "SETTLE_S"]),
        pid_gains=json.loads(os.environ[prefix + "PID_GAINS"]),
        lqr_abqr=json.loads(os.environ[prefix + "LQR_ABQR"]),
        rho=json.loads(os.environ[prefix + "RHO"]),
        **options,
    )
