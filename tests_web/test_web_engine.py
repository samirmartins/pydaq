import base64
import json
import pickle

import numpy as np
import pytest


def test_get_data_with_fir_and_iir_filters_reduce_sensor_noise():
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(plant_id="solenoid_hysteresis", board_family="arduino")
    raw = eng.run_get_data(
        {"ts": 0.004, "session_duration": 1.6, "channels": ["A0"], "u_bias": 3.0, "filter": None}
    )
    assert len(raw["time"]) == len(raw["channels"]["A0"])
    assert raw["artifacts"]["time.dat"]
    assert raw["artifacts"]["data.dat"]
    assert "timing.json" in raw["artifacts"]

    fir = eng.run_get_data(
        {
            "ts": 0.004,
            "session_duration": 1.6,
            "channels": ["A0"],
            "u_bias": 3.0,
            "filter": {"kind": "fir", "mode": "lowpass", "order": 31, "cutoff": [8.0]},
        }
    )
    iir = eng.run_get_data(
        {
            "ts": 0.004,
            "session_duration": 1.6,
            "channels": ["A0"],
            "u_bias": 3.0,
            "filter": {"kind": "iir", "mode": "lowpass", "order": 4, "cutoff": [8.0]},
        }
    )
    raw_tail = np.array(raw["channels"]["A0"][-150:])
    fir_tail = np.array(fir["channels_filtered"]["A0"][-150:])
    iir_tail = np.array(iir["channels_filtered"]["A0"][-150:])
    assert np.std(fir_tail) < np.std(raw_tail) * 0.35
    assert np.std(iir_tail) < np.std(raw_tail) * 0.35
    assert fir["bode"]["nyquist_hz"] == pytest.approx(125.0)
    assert len(fir["bode"]["mag_db"]) == len(fir["bode"]["freq_hz"])

    prev = eng.preview_filter({"ts": 0.004, "kind": "iir", "mode": "bandpass", "order": 3, "cutoff": [8.0, 25.0]})
    assert prev["nyquist_hz"] == pytest.approx(125.0)
    assert len(prev["phase_deg"]) == len(prev["freq_hz"])


def test_send_data_and_step_response_with_zn_tuning():
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(plant_id="rc_two_stage", board_family="arduino")
    sent = eng.run_send_data({"ts": 0.05, "waveform": [0.0, 1.0, 2.0, 2.0, 3.0, 3.0], "save_time": True})
    assert len(sent["time"]) == 6
    assert "time.dat" in sent["artifacts"]

    step = eng.run_step_response(
        {"ts": 0.05, "session_duration": 6.0, "u_init": 0.0, "u_final": 3.0, "step_time": 0.5, "controller_type": "PID"}
    )
    assert step["output"][-1] == pytest.approx(3.0, abs=0.15)
    zn = step["zn"]
    assert zn["K"] == pytest.approx(1.0, rel=0.08)
    assert zn["L"] > 0.0 and zn["tau"] > 0.0
    assert zn["Kp"] > 0.0 and zn["Ki"] > 0.0 and zn["Kd"] > 0.0
    assert eng.last_step is not None


def test_all_seven_excitations_and_auto_prbs():
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(plant_id="rc_two_stage", board_family="arduino")
    waveforms = ("prbs", "aprbs", "multisine", "chirp", "band_limited_noise", "ternary_prs", "double_pulse")
    for wf in waveforms:
        prev = eng.preview_excitation(
            {"waveform": wf, "ts": 0.05, "duration": 6.0, "ao_min": 1.0, "ao_max": 3.5}
        )
        assert len(prev["u"]) == len(prev["time"]) and len(prev["u"]) >= 20
        assert prev["crest_factor"] >= 1.0
        assert len(prev["freq_hz"]) == len(prev["mag"])

    auto = eng.design_auto_prbs({"ts": 0.05, "ao_min": 1.0, "ao_max": 3.5, "probe_duration": 6.0})
    assert auto["prbs_bits"] >= 3
    assert auto["var_tb"] >= 1
    assert auto["recommended_duration"] > 0.0


def test_get_model_arx_narx_syspy_and_report():
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(plant_id="rc_two_stage", board_family="arduino")
    res = eng.run_get_model(
        {
            "ts": 0.05,
            "session_duration": 10.0,
            "excitation": "prbs",
            "ao_min": 1.0,
            "ao_max": 4.0,
            "degree": 1,
            "out_lag": 2,
            "inp_lag": 2,
            "selection_method": "frols",
            "information_criterion": "aic",
            "basis": "polynomial",
            "estimator": "LeastSquares",
            "ext_lsq": False,
        }
    )
    assert res["metrics"]["rrse"] < 0.25
    assert res["arx_equation"]
    assert res["hz_latex"]
    assert res["hs_latex"]
    assert len(res["terms"]) >= 1
    assert "Validation" in res["report_md"]
    model = pickle.loads(base64.b64decode(res["syspy_b64"]))
    assert hasattr(model, "predict")
    assert len(eng.model_history) == 1

    # Also verify nonlinear basis (Legendre / NARX) works cleanly
    narx = eng.run_get_model(
        {
            "ts": 0.1,
            "session_duration": 12.0,
            "excitation": "aprbs",
            "ao_min": 0.5,
            "ao_max": 4.0,
            "degree": 2,
            "out_lag": 2,
            "inp_lag": 2,
            "selection_method": "frols",
            "information_criterion": "bic",
            "basis": "legendre",
            "estimator": "LeastSquares",
            "ext_lsq": False,
        }
    )
    assert narx["equation_latex"]
    assert len(eng.model_history) == 2


def test_offline_search_and_live_identification():
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(plant_id="rc_two_stage", board_family="arduino")
    with pytest.raises(ValueError, match="at least 3"):
        eng.run_offline_search({"ts": .05, "session_duration": 10.})
    off = eng.run_offline_search(
        {
            "ts": 0.05,
            "session_duration": 25.0,
            "ao_min": 1.0,
            "ao_max": 4.0,
            "degrees": [1, 2],
            "out_lags": [1, 2],
            "inp_lags": [1, 2],
            "methods": ["frols"],
            "bases": ["polynomial"],
        }
    )
    assert len(off["candidates"]) == 8
    assert off["winner"]["reserved_rrse"] < 0.35
    assert off["winner"]["syspy_b64"]

    live = eng.run_live_identification(
        {
            "ts": 0.1,
            "session_duration": 10.0,
            "window_mode": "last_n",
            "window_size": 60,
            "update_every": 25,
            "degree": 1,
            "out_lag": 2,
            "inp_lag": 2,
        }
    )
    assert len(live["snapshots"]) >= 2
    assert any(s["phase"] == "training" for s in live["bands"])
    assert any(s["phase"] == "validation" for s in live["bands"])
    assert live["kept_model"]["syspy_b64"]


def test_static_sweep_hysteresis_and_pareto_analysis():
    from virtual_lab.sim_web.engine import WebSessionEngine

    sol = WebSessionEngine(plant_id="solenoid_hysteresis", board_family="arduino")
    sweep = sol.run_static_sweep({"u_min": 0.0, "u_max": 5.0, "points": 11, "settle_s": 0.3, "ts": 0.02, "return_sweep": True})
    assert len(sweep["ascending"]["u"]) == 11
    assert len(sweep["descending"]["u"]) == 11
    # Verify real magnetic hysteresis separation at midpoint
    mid_idx = 5
    assert sweep["descending"]["y"][mid_idx] - sweep["ascending"]["y"][mid_idx] > 0.15

    therm = WebSessionEngine(plant_id="thermal_rig", board_family="arduino")
    pareto = therm.run_pareto_analysis(
        {
            "ts": 0.5,
            "session_duration": 80.0,
            "ao_min": 0.5,
            "ao_max": 4.5,
            "degree": 2,
            "out_lag": 2,
            "inp_lag": 2,
            "static_source": "theoretical",
            "weights": [0.0, 0.25, 0.5, 0.75, 1.0],
        }
    )
    assert len(pareto["points"]) >= 2
    assert len(pareto["front_indices"]) >= 1
    assert "dynamic_best" in pareto["extremes"]
    assert "static_best" in pareto["extremes"]
    assert pareto["equilibria"]


def test_pid_lqr_ddc_benchmark_and_hardware_tools():
    from virtual_lab.sim_web.engine import WebSessionEngine

    # PID on DC Motor with bumpless Ki update + disturbance
    motor = WebSessionEngine(plant_id="dc_motor", board_family="arduino")
    pid_res = motor.run_pid_control(
        {
            "mode": "hardware",
            "ts": 0.02,
            "session_duration": 3.0,
            "setpoint": 2.5,
            "type": "PID",
            "kp": 2.0,
            "ki": 3.0,
            "kd": 0.05,
            "disturbance_at_s": 1.8,
            "disturbance_amp": 0.5,
            "ki_update_at_s": 1.2,
            "ki_new": 5.0,
        }
    )
    assert abs(pid_res["output"][-1] - 2.5) < 0.45
    assert "controls.dat" in pid_res["artifacts"]

    # LQR design + closed-loop simulation
    rc = WebSessionEngine(plant_id="rc_two_stage", board_family="arduino")
    design = rc.design_lqr(
        {
            "A": [[0.82, 0.0], [0.09, 0.90]],
            "B": [[0.18], [0.0]],
            "C": [[0.0, 1.0]],
            "D": [[0.0]],
            "Q": [[1.0, 0.0], [0.0, 8.0]],
            "R": [[0.5]],
        }
    )
    assert design["stable"] is True
    assert len(design["K"][0]) == 2
    lqr_res = rc.run_lqr_control(
        {
            "mode": "simulation",
            "ts": 0.05,
            "session_duration": 4.0,
            "A": [[0.82, 0.0], [0.09, 0.90]],
            "B": [[0.18], [0.0]],
            "C": [[0.0, 1.0]],
            "D": [[0.0]],
            "Q": [[1.0, 0.0], [0.0, 8.0]],
            "R": [[0.5]],
            "reference": [2.0] * 80,
        }
    )
    assert len(lqr_res["y"]) == 80
    assert len(lqr_res["x"]) == 80

    # DDC NCbT 2-stage cycle on RC Network
    ddc_res = rc.run_ddc_ncbt(
        {
            "ts": 0.05,
            "collect_duration": 5.0,
            "control_duration": 4.0,
            "ao_min": 1.0,
            "ao_max": 4.0,
            "setpoint": 2.5,
            "l": 10,
            "num_m": [0.25],
            "den_m": [1.0, -0.75],
            "excitation_source": "prbs",
        }
    )
    assert ddc_res["rho"] is not None
    assert len(ddc_res["control"]["measured"]) >= 10
    assert len(ddc_res["collect"]["y"]) >= 20

    # Benchmark & firmware tools
    bench = rc.run_benchmark({"board_family": "arduino", "channels": 2, "ts": 0.01})
    assert bench["acquisition"]["precision"]["worker_hz"] > 0
    assert bench["acquisition"]["performance"]["board_floor_ms"] < bench["acquisition"]["precision"]["board_floor_ms"]
    assert "PYDAQ Benchmark" in bench["report_text"]

    rc.set_board_fault("missing_firmware")
    assert rc.check_firmware()["ok"] is False
    assert rc.upload_firmware()["ok"] is True
    assert rc.check_firmware()["ok"] is True


def test_filter_designs_windows_iir_families_and_order_rules():
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(plant_id="solenoid_hysteresis", board_family="arduino")
    b_ham = eng.preview_filter({"ts": 0.004, "kind": "fir", "design": "Hamming", "mode": "lowpass", "order": 20, "cutoff": [20.0]})
    b_blk = eng.preview_filter({"ts": 0.004, "kind": "fir", "design": "Blackman", "mode": "lowpass", "order": 20, "cutoff": [20.0]})
    b_kai = eng.preview_filter({"ts": 0.004, "kind": "fir", "design": "Kaiser", "mode": "lowpass", "order": 20, "cutoff": [20.0]})
    assert b_ham["design"] == "Hamming" and b_blk["design"] == "Blackman" and b_kai["design"] == "Kaiser"
    assert not np.allclose(b_ham["mag_db"], b_blk["mag_db"])

    with pytest.raises(ValueError, match="even order"):
        eng.preview_filter({"ts": 0.004, "kind": "fir", "design": "Hamming", "mode": "highpass", "order": 15, "cutoff": [20.0]})

    b_but = eng.preview_filter({"ts": 0.004, "kind": "iir", "design": "Butterworth", "mode": "lowpass", "order": 4, "cutoff": [20.0]})
    b_c1 = eng.preview_filter({"ts": 0.004, "kind": "iir", "design": "Chebyshev Type I", "mode": "lowpass", "order": 4, "cutoff": [20.0], "rp": 2.0})
    b_c2 = eng.preview_filter({"ts": 0.004, "kind": "iir", "design": "Chebyshev Type II", "mode": "lowpass", "order": 4, "cutoff": [20.0], "rs": 35.0})
    b_ell = eng.preview_filter({"ts": 0.004, "kind": "iir", "design": "Elliptic", "mode": "lowpass", "order": 4, "cutoff": [20.0], "rp": 1.0, "rs": 40.0})
    assert not np.allclose(b_but["mag_db"], b_c1["mag_db"])
    assert not np.allclose(b_but["mag_db"], b_c2["mag_db"])
    assert not np.allclose(b_c1["mag_db"], b_ell["mag_db"])


def test_start_at_trimming_and_custom_excitation_params():
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(plant_id="rc_two_stage", board_family="arduino")
    res = eng.run_get_model(
        {
            "ts": 0.05,
            "session_duration": 10.0,
            "start_at": 2.0,
            "excitation": "multisine",
            "frequencies": [0.2, 0.5, 1.1],
            "amplitudes": [0.4, 0.4, 0.4],
            "bias": 2.5,
            "degree": 1,
            "out_lag": 2,
            "inp_lag": 2,
        }
    )
    assert res["start_at"] == pytest.approx(2.0)
    assert res["time_valid"][0] >= 2.0


def test_lqr_hardware_mode_drives_physical_plant_vs_simulation():
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(plant_id="dc_motor", board_family="arduino")
    cfg_base = {
        "ts": 0.05,
        "session_duration": 3.0,
        "A": [[0.82, 0.0], [0.09, 0.90]],
        "B": [[0.18], [0.0]],
        "C": [[0.0, 1.0]],
        "D": [[0.0]],
        "Q": [[1.0, 0.0], [0.0, 8.0]],
        "R": [[0.5]],
        "reference": [2.0] * 60,
    }
    sim = eng.run_lqr_control({**cfg_base, "mode": "simulation"})
    hw = eng.run_lqr_control({**cfg_base, "mode": "hardware"})
    assert sim["mode"] == "simulation" and hw["mode"] == "hardware"
    # Hardware mode drives the actual DC motor through virtual Arduino board, so trajectories differ materially
    assert not np.allclose(sim["y"], hw["y"], atol=0.05)
    assert "output.dat" in hw["artifacts"]


def test_ddc_exact_controller_and_recorded_data_estimation():
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(plant_id="rc_two_stage", board_family="arduino")
    ddc = eng.run_ddc_ncbt(
        {
            "ts": 0.05,
            "collect_duration": 15.0,
            "control_duration": 10.0,
            "setpoint": 2.5,
            "l": 12,
            "num_m": [0.0, 0.0, 0.10],
            "den_m": [1.0, -0.90],
        }
    )
    assert len(ddc["tf_num"]) >= 1 and len(ddc["tf_den"]) >= 1
    assert ddc["estimation_seconds"] > 0
    # Exact DataDrivenController tracks setpoint stably without 1/Ts blowup
    assert abs(ddc["control"]["measured"][-1] - 2.5) < 0.6

    # Open-loop estimation from recorded (u, y)
    est_ol = eng.estimate_ddc_from_data(
        {
            "ts": 0.05,
            "u": ddc["collect"]["u"],
            "y": ddc["collect"]["y"],
            "t": ddc["collect"]["time"],
            "num_m": [0.0, 0.0, 0.10],
            "den_m": [1.0, -0.90],
            "l": 12,
        }
    )
    assert est_ol["mode"] == "open_loop"
    assert len(est_ol["rho"]) == 2

    # Closed-loop estimation from recorded (u, y, r)
    est_cl = eng.estimate_ddc_from_data(
        {
            "ts": 0.05,
            "u": ddc["control"]["applied"],
            "y": ddc["control"]["measured"],
            "r": ddc["control"]["setpoint"],
            "t": ddc["control"]["time"],
            "num_m": [0.0, 0.0, 0.10],
            "den_m": [1.0, -0.90],
            "l": 6,
        }
    )
    assert est_cl["mode"] == "closed_loop"
    assert len(est_cl["rho"]) == 2


def test_live_pid_streaming_and_online_retuning():
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(plant_id="rc_two_stage", board_family="arduino")
    eng.pid_live_start({"mode": "hardware", "ts": 0.05, "setpoint": 2.0, "type": "PID", "kp": 2.0, "ki": 2.0, "kd": 0.05})
    chunk1 = eng.pid_live_step({"steps": 30})
    assert len(chunk1["time"]) == 30
    eng.pid_live_update({"setpoint": 3.5, "ki": 3.0, "disturbance": 0.2})
    chunk2 = eng.pid_live_step({"steps": 50, "delta": False})
    assert len(chunk2["time"]) == 80
    assert chunk2["setpoint"][-1] == pytest.approx(3.5)
    assert abs(chunk2["output"][-1] - 3.5) < 0.6


def test_pareto_merr_sweep_and_three_objective_equilibria():
    from virtual_lab.sim_web.engine import WebSessionEngine

    eng = WebSessionEngine(plant_id="thermal_rig", board_family="arduino")
    res_3obj = eng.run_pareto_analysis(
        {
            "ts": 0.5,
            "session_duration": 60.0,
            "method": "ails",
            "static_source": "theoretical",
            "include_static_gain": True,
            "count": 6,
            "degree": 2,
            "out_lag": 2,
            "inp_lag": 2,
        }
    )
    assert res_3obj["include_static_gain"] is True
    assert len(res_3obj["weights"]) == 6
    assert len(set(map(tuple, res_3obj["weights"]))) == 6
    assert res_3obj["rejected"]
    assert all(np.isfinite(point["gain_rmse"]) for point in res_3obj["points"])
    assert all("spectral_radius" in eq for eq in res_3obj["equilibria"])

    res_merr = eng.run_pareto_analysis(
        {
            "ts": 0.5,
            "session_duration": 60.0,
            "method": "merr",
            "static_source": "sweep",
            "static_points": 8,
            "settle_s": 1.0,
            "weights": [0.0, 0.5, 1.0],
            "degree": 2,
            "out_lag": 2,
            "inp_lag": 2,
        }
    )
    assert res_merr["method"] == "merr"
    assert not res_merr["rejected"]
    groups = [set(map(tuple, p["equivalent_weights"])) for p in res_merr["points"]]
    # The published evaluator groups numerically identical structures and coefficients.
    assert groups == [{(), (1., 0.)}, {(0., 1.)}, {(.5, .5)}]
    assert all(np.isfinite(p["dynamic_rrse"]) for p in res_merr["points"])
