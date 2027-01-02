import numpy as np
import pytest


def test_plants_static_curves_and_delay_branches():
    from virtual_lab.sim_web.plants import create_plant

    for pid in ("rc_two_stage", "thermal_rig", "dc_motor", "solenoid_hysteresis"):
        p = create_plant(pid)
        curve = p.static_curve([0.0, 2.0, 4.0], board_family="arduino")
        assert len(curve) == 3
        assert np.all(np.isfinite(curve))
        curve_ni = p.static_curve([-3.0, 0.0, 3.0], board_family="nidaq")
        assert len(curve_ni) == 3

    rc = create_plant("rc_two_stage")
    rc.step(2.0, 0.05)
    assert rc._delay.push_and_sample(-5.0, 0.0) == pytest.approx(0.0)


def test_boards_edge_branches():
    from virtual_lab.sim_web.boards import VirtualArduinoBoard, create_virtual_board

    ard = VirtualArduinoBoard()
    ard.set_fault("disconnected")
    assert ard.check_firmware()["ok"] is False
    assert ard.upload_firmware()["ok"] is False

    with pytest.raises(ValueError, match="Unknown board family"):
        create_virtual_board("serial_magic")


def test_engine_edge_paths_and_selectors():
    from virtual_lab.sim_web.engine import WebSessionEngine, _compute_zn

    eng = WebSessionEngine(plant_id="rc_two_stage", board_family="arduino")
    assert eng.select_plant("dc_motor")["id"] == "dc_motor"
    assert eng.reset_plant()["ok"] is True

    # NI-DAQ board selection, firmware check/upload, fault handling, and benchmark
    info = eng.select_board("nidaq", device="Dev2", resolution_bits=16, terminal="Diff")
    assert "USB-6211" in info["label"]
    assert eng.check_firmware()["ok"] is True
    assert eng.upload_firmware()["ok"] is True
    eng.set_board_fault("timeout")
    assert eng.check_firmware()["ok"] is False
    eng.set_board_fault(None)
    ni_bench = eng.run_benchmark({"board_family": "nidaq", "channels": 2, "ts": 0.005})
    assert set(ni_bench["acquisition"]) == {"timed"}
    assert ni_bench["acquisition"]["timed"]["worker_hz"] > 0

    # Filter validation errors
    with pytest.raises(ValueError, match="Nyquist"):
        eng.preview_filter({"ts": 0.01, "kind": "fir", "mode": "lowpass", "cutoff": [99.0]})
    with pytest.raises(ValueError, match="two strictly increasing"):
        eng.preview_filter({"ts": 0.01, "kind": "iir", "mode": "bandpass", "cutoff": [20.0, 10.0]})

    # Unsupported excitation error
    with pytest.raises(ValueError, match="Unsupported excitation"):
        eng.preview_excitation({"waveform": "magic_wave", "ts": 0.05, "duration": 2.0})

    # ZN controller modes P, PI, and flat zero-response fallback
    t = np.linspace(0.0, 4.0, 81)
    u = np.where(t >= 0.5, 2.0, 0.0)
    y_flat = np.zeros_like(t)
    assert _compute_zn(t, u, y_flat)["Kp"] == 0.0
    y_step = np.where(t >= 0.5, 2.0 * (1.0 - np.exp(-(t - 0.5) / 0.5)), 0.0)
    assert _compute_zn(t, u, y_step, "P")["Ki"] == 0.0
    assert _compute_zn(t, u, y_step, "PI")["Kd"] == 0.0

    # Auto-PRBS + simulation PID + last_step DDC + custom (u, y) get_model
    eng.select_plant("rc_two_stage")
    eng.select_board("arduino", port="COM1", adc_profile="precision")
    step = eng.run_step_response({"ts": 0.05, "session_duration": 6.0, "u_init": 0.0, "u_final": 3.0})
    auto_fit = eng.run_get_model(
        {"ts": 0.05, "automatic_prbs": True, "ao_min": 1.0, "ao_max": 3.5, "degree": 1, "out_lag": 2, "inp_lag": 2}
    )
    assert auto_fit["metrics"]["rrse"] < 0.35

    custom_fit = eng.run_get_model(
        {"ts": 0.05, "u": step["input"], "y": step["output"], "degree": 1, "out_lag": 1, "inp_lag": 1}
    )
    assert "metrics" in custom_fit

    sim_pid = eng.run_pid_control({"mode": "simulation", "ts": 0.05, "session_duration": 2.0, "setpoint": 2.0, "type": "PI", "kp": 1.2, "ki": 1.0})
    assert len(sim_pid["output"]) >= 20

    ddc_step = eng.run_ddc_ncbt(
        {
            "mode": "simulation",
            "ts": 0.05,
            "excitation_source": "last_step",
            "control_duration": 2.0,
            "beta": [([1.0], [1.0, -1.0]), ([0.0, 1.0], [1.0, -1.0])],
        }
    )
    assert len(ddc_step["rho"]) == 2

    # Estimate DDC validation branches
    with pytest.raises(ValueError, match="identical length"):
        eng.estimate_ddc_from_data({"u": [1.0, 2.0], "y": [1.0]})
    with pytest.raises(ValueError, match="same length"):
        eng.estimate_ddc_from_data({"u": [1.0] * 12, "y": [1.0] * 12, "t": [0.0] * 5})
    with pytest.raises(ValueError, match="same length"):
        eng.estimate_ddc_from_data({"u": [1.0] * 12, "y": [1.0] * 12, "r": [1.0] * 5})

    # Live PID error, simulation mode, and full live retune branches
    fresh = WebSessionEngine(plant_id="rc_two_stage", board_family="arduino")
    with pytest.raises(RuntimeError, match="No active live PID"):
        fresh.pid_live_update({"setpoint": 1.0})
    with pytest.raises(RuntimeError, match="No active live PID"):
        fresh.pid_live_step({"steps": 5})
    fresh.pid_live_start({"mode": "simulation", "ts": 0.05, "setpoint": 2.0, "type": "PID", "kp": 1.5, "ki": 1.0, "kd": 0.02})
    fresh.pid_live_update({"type": "PI", "kp": 2.0, "ki": 1.5, "kd": 0.01, "setpoint": 2.5, "disturbance": 0.1})
    sim_chunk = fresh.pid_live_step({"steps": 12})
    assert len(sim_chunk["time"]) == 12

    # Pareto imported static points & polynomial coefficients branches
    therm = WebSessionEngine(plant_id="thermal_rig", board_family="arduino")
    u_imp = np.linspace(0.5, 4.5, 10).tolist()
    y_imp = therm.plant.static_curve(u_imp).tolist()
    p_imp = therm.run_pareto_analysis(
        {"ts": 0.5, "session_duration": 45.0, "static_source": "imported", "static_u": u_imp, "static_y": y_imp, "weights": [0.2, 0.8]}
    )
    assert [p["w_dyn"] for p in p_imp["points"] if p["method"] == "ails"] == [0.2, 0.8]
    p_poly = therm.run_pareto_analysis(
        {"ts": 0.5, "session_duration": 45.0, "static_source": "theoretical", "coefficients": [0.0, 0.4, 0.08], "weights": [0.2, 0.8]}
    )
    assert [p["w_dyn"] for p in p_poly["points"] if p["method"] == "ails"] == [0.2, 0.8]
