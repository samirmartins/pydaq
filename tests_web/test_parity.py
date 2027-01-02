"""Scientific and integration regressions for the browser engine."""
import io
import json

import numpy as np
import pytest


@pytest.fixture
def engine():
    from virtual_lab.sim_web.engine import WebSessionEngine
    return WebSessionEngine()


def test_filter_phase_keeps_the_first_sample_after_every_phase_wrap(engine):
    from scipy.signal import firwin, freqz
    from pydaq.guis.gui_helpers import filter_phase_data

    config = dict(kind="fir", design="Hamming", mode="lowpass", ts=.05, order=10, cutoff=[.1])
    data = engine.preview_filter(config)
    frequency, response = freqz(firwin(11, .1, fs=20), worN=512, fs=20)
    expected_x, expected_y = filter_phase_data(frequency, response, np.abs(response))
    assert len(expected_x) > len(frequency)
    np.testing.assert_allclose(data["phase_freq_hz"], expected_x)
    np.testing.assert_allclose(np.asarray(data["phase_deg_wrapped"],float), expected_y, equal_nan=True)


def test_sample_before_hold(engine):
    data = engine.run_send_data(dict(input_channel="A1", ts=.05, waveform=[5.] * 20))
    expected = 5 * (1 - np.exp(-np.array(data["time"]) / .22))
    np.testing.assert_allclose(data["measured"], expected, atol=.02)


def test_lqr_direct_feedthrough(engine):
    cfg = dict(A=[[.8]], B=[[.2]], C=[[1]], D=[[.5]], Q=[[1]], R=[[1]], reference=[1.] * 150)
    result = engine.run_lqr_control(dict(cfg, mode="simulation"))
    assert result["y"][-1] == pytest.approx(1)
    assert min(result["u"]) > 0
    assert max(result["u"]) < 5
    with pytest.raises(ValueError, match="gain"):
        engine.run_lqr_control(dict(cfg, D=[[-1.]]))


@pytest.mark.parametrize("method", ["run_pid_control", "run_lqr_control", "run_ddc_ncbt"])
def test_hardware_channels(engine, method, monkeypatch):
    calls = []
    step = engine.board.step_plant

    def track(*args, **kwargs):
        calls.append((kwargs.get("channels"), kwargs.get("output_channel")))
        return step(*args, **kwargs)

    monkeypatch.setattr(engine.board, "step_plant", track)
    cfg = dict(input_channel="A1", output_channel="D9", ts=.05,
               A=[[.8]], B=[[.2]], C=[[1]], Q=[[1]], R=[[1]])
    getattr(engine, method)(cfg)
    assert calls and all(pair == (["A1"], "D9") for pair in calls)


def test_pid_stream_and_pd(engine):
    cfg = dict(type="PD", ts=.05, input_channel="A1", kp=.8, kd=.03, mode="simulation")
    engine.pid_live_start(cfg)
    first = engine.pid_live_step(dict(steps=10, delta=True))
    second = engine.pid_live_step(dict(steps=10, delta=True))
    assert len(second["time"]) == 10 and "artifacts" not in second
    assert first["output"][0] == 0
    assert first["output"][1] == pytest.approx(2*(1-np.exp(-.05/.22)), abs=1e-5)
    assert first["control"][1] == pytest.approx(.8*first["error"][1] - .03*first["output"][1]/.05)
    for _ in range(100):
        chunk = engine.pid_live_step(dict(steps=50, delta=True))
        assert len(json.dumps(chunk)) < 10000
    assert len(engine.pid_export({})["time.dat"].splitlines()) == 5020


def test_iir_roundtrip(engine):
    from scipy.signal import lfilter
    out = engine.run_get_data(dict(filter=dict(kind="iir", order=3, mode="lowpass", cutoff=[2.])))
    b, a = np.loadtxt(io.StringIO(out["artifacts"]["filter_coeffs.dat"])).T
    np.testing.assert_allclose(lfilter(b, a, out["channels"]["A0"]), out["channels_filtered"]["A0"], atol=1e-10)


def test_benchmark_consistent(engine):
    result = engine.run_benchmark({})
    ctl = result["control"]
    assert np.median(ctl["histogram_ms"]) == pytest.approx(ctl["median_ms"])
    assert f"p99 {ctl['p99_ms']:.3f}" in result["report_text"]
    assert "simulated" in result["report_text"].lower()


def test_benchmark_reports_only_timing_modes_supported_by_selected_virtual_firmware(engine):
    legacy = engine.run_benchmark({"board_family":"arduino", "channels":3, "fault":"legacy_firmware"})
    assert list(legacy["acquisition"]) == ["timed"]
    assert "PYDAQ3" in legacy["report_text"] and "Performance" not in legacy["report_text"]
    with pytest.raises(ValueError, match="firmware"):
        engine.run_benchmark({"board_family":"arduino", "fault":"missing_firmware"})
    with pytest.raises(ValueError, match="1.*6"):
        engine.run_benchmark({"board_family":"arduino", "channels":7})


def test_offline_reuses_record_and_desktop_search(engine, monkeypatch, tmp_path, qtbot):
    from pydaq.utils import offline_identification as offline
    from pydaq.system_identification import SystemIdentification

    from PySide6 import QtWidgets as W
    from pydaq.guis.offline_identification import OfflineIdentificationWindow
    from pydaq.utils.identification import IdentificationRecord

    cfg = dict(ts=.05, session_duration=20, excitation="aprbs", input_channel="A1", output_channel="D9", seed=44)
    fit = engine.run_get_model(cfg)
    record = fit["recording"]
    assert record["input_channel"] == "A1"
    assert record["excitation"] == "aprbs"
    monkeypatch.setattr(engine, "_run_plant_series", lambda *a, **kw: pytest.fail("reacquired"))
    seen = []
    original = offline.search_offline

    def search(rec, *args, **kwargs):
        np.testing.assert_array_equal(rec.response, record["y"])
        result = original(rec, *args, **kwargs)
        seen.append(result)
        return result

    monkeypatch.setattr(offline, "search_offline", search)
    attempts = []
    estimate = SystemIdentification._estimate_model

    def track(self, x, y):
        attempts.append((self.selection_method, len(x)))
        if len(attempts) == 1:
            raise ValueError("rejected")
        return estimate(self, x, y)

    monkeypatch.setattr(SystemIdentification, "_estimate_model", track)
    result = engine.run_offline_search(dict(recording=record, budget=4, methods=["frols","aols"]))
    assert len(attempts) == 4 and len(set(attempts)) == 2
    assert all(size == int(len(record["y"]) * .6) for _, size in attempts)
    rec = IdentificationRecord(record["u"], record["y"], record["time"], 0, 0, len(record["y"]), (.05, "s"), None)
    dialog = OfflineIdentificationWindow(SystemIdentification(), rec, {}, previously_seen=False)
    qtbot.addWidget(dialog)
    dialog._render_result(seen[0])
    path = tmp_path / "offline.json"
    monkeypatch.setattr(W.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    dialog.export_report()
    import json
    assert result["report"] == json.loads(path.read_text())
    assert result["ranking_rows"] == [[dialog.ranking.item(r, c).text() for c in range(3)]
                                      for r in range(dialog.ranking.rowCount())]
    assert result["test_text"] == dialog.test_label.text()
    assert result["status_text"] == dialog.progress_note.text()
    assert result["winner"]["reserved_rrse"] == seen[0].test_rrse
    winner = result["winner"]
    best = seen[0].ranked[0]
    np.testing.assert_array_equal(winner["yhat_test"], seen[0].test_prediction)
    np.testing.assert_array_equal(winner["yhat_valid"], best.prediction)
    np.testing.assert_array_equal(winner["y_valid"], record["y"][seen[0].partition.validation_score])
    assert winner["metrics"]["rrse"] == result["candidates"][0]["val_rrse"]
    assert winner["autocorr"]["values"] and winner["crosscorr"]["values"]
    from virtual_lab.sim_web.saved_model import read_saved_model
    np.testing.assert_array_equal(read_saved_model(winner["syspy_b64"]).theta, best.model.theta)


def test_live_never_uses_future_samples(engine):
    cfg = dict(ts=.1, session_duration=10.3, window_size=60, window_mode="last_n", update_every=25)
    engine.live_start(cfg)
    for end in [50,75,100,103]:
        result = engine.live_next({})
        assert len(result["recording"]["y"]) == end
        assert result["kept_model"]["time_valid"][-1] == pytest.approx((end-1)*.1)
        assert result["bands"][0]["start_t"] == pytest.approx(max(0,end-60)*.1)
        assert result["bands"][1]["end_t"] == pytest.approx((end-1)*.1)
        assert result["done"] == (end == 103)


def test_pareto_reuses_data_and_reserves_test(engine, monkeypatch):
    r = engine.run_get_model(dict(ts=.05, session_duration=20))["recording"]
    monkeypatch.setattr(engine, "_run_plant_series", lambda *a, **kw: pytest.fail("reacquired"))
    cfg = dict(recording=r, include_static_gain=True, count=6)
    result = engine.run_pareto_analysis(cfg)
    assert all(np.isfinite(p["gain_rmse"]) for p in result["points"])
    assert result["recording"] == r
    assert result["test_start"] == 320
    tested = engine.pareto_test(dict(index=result["front_indices"][0]))
    assert np.isfinite(tested["reserved_rrse"]) and tested["syspy_b64"]
    with pytest.raises(ValueError, match="already"):
        engine.pareto_test(dict(index=1))


def test_merr_errors_do_not_become_ails(engine, monkeypatch):
    from pydaq.system_identification import SystemIdentification

    def fail(*args, **kwargs):
        raise ValueError("MERR rejected")

    monkeypatch.setattr(SystemIdentification, "_estimate_model", fail)
    with pytest.raises(ValueError, match="MERR rejected"):
        engine.run_pareto_analysis(dict(method="merr", ts=.05, session_duration=10))


def test_send_multiple_columns_and_broadcast(engine):
    cfg = dict(output_channels=["D9", "D2"], waveform=[[1.,4.],[2.,1.],[3.,0.]])
    with pytest.raises(ValueError, match=r"D2 does not support PWM on UNO; use a PWM pin"):
        engine.run_send_data(cfg)
    cfg["waveform"] = [[1.,5.],[2.,0.],[3.,0.]]
    r = engine.run_send_data(cfg)
    assert len(r["time"]) == 3
    assert r["applied_channels"]["D2"] == [5.,0.,0.]
    np.testing.assert_allclose(r["applied_channels"]["D9"], [1.,2.,3.], atol=.011)
    assert np.loadtxt(io.StringIO(r["artifacts"]["input.dat"]), delimiter=",").shape == (3,2)
    engine.select_board("nidaq", device="Dev2")
    r = engine.run_send_data(dict(output_channels=["ao0","ao1"], waveform=[-2.,3.]))
    assert r["applied_channels"]["ao0"] == r["applied_channels"]["ao1"]
    with pytest.raises(ValueError, match="column"):
        engine.run_send_data(dict(output_channels=["ao0"], waveform=[[1,2],[2,3]]))


def test_board_specific_pins(engine):
    with pytest.raises(ValueError, match="D53"):
        engine.run_send_data(dict(output_channel="D53"))
    with pytest.raises(ValueError, match="A15"):
        engine.run_get_data(dict(channels=["A15"]))
    engine.select_board("arduino", port="COM3")
    assert engine.run_send_data(dict(output_channel="D53", waveform=[5.,0.]))["applied"][1] == 0.
    assert engine.run_send_data(dict(output_channel="D2", waveform=[1.,2.]))["applied"][0] == pytest.approx(1.)
    assert "A15" in engine.run_get_data(dict(channels=["A15"]))["channels"]


def test_pid_parity_through_setpoint_change_and_saturation(engine):
    from pydaq.pid_control import PIDControl
    desktop = PIDControl(1., .4, .05, setpoint=2., period=.05)
    engine.pid_live_start(dict(ts=.05, kp=1., ki=.4, kd=.05, setpoint=2.))
    for sp in (2., 3., 7., .5, 2.):
        desktop.setpoint = sp
        engine.pid_live_update(dict(setpoint=sp))
        chunk = engine.pid_live_step(dict(steps=10, delta=True))
        for y, u in zip(chunk["output"], chunk["control"]):
            desktop.control, _ = desktop.update(y)
            desktop._clamp_control_with_anti_windup(0., 5.)
            assert u == engine.board.quantize_ao(desktop.control)


def test_pid_physical_feedback(engine):
    engine.select_plant("thermal_rig")
    engine.pid_live_start(dict(unit="Temperature (C)", setpoint=26., type="P", kp=1., mode="simulation"))
    frame = engine.pid_live_step(dict(steps=1))
    assert frame["output"] == [25.]
    assert frame["control"] == [1.]


def test_live_pid_uses_entered_continuous_plant(engine):
    cfg = dict(mode="simulation", type="P", kp=1., ts=.05, setpoint=2.5,
               numerator="1", denominator="1*s+0.2")
    engine.pid_live_start(cfg)
    result = engine.pid_live_step(dict(steps=3))
    # v0.0.9 exports the measurement before holding the next control.
    y1 = .12437707813539974
    alpha = np.exp(-.2 * .05)
    np.testing.assert_allclose(result["output"], [0., y1, alpha*y1 + (1-alpha)/.2*(2.5-y1)])
    np.testing.assert_allclose(result["control"][:2], [2.5, 2.5-y1])
    # A simulated transfer function has no Arduino 0..5 V output clamp.
    engine.pid_live_start(dict(cfg, kp=4., numerator="2", denominator="s+1"))
    frame = engine.pid_live_step(dict(steps=2))
    np.testing.assert_allclose(frame["output"], [0., 20.*(1.-np.exp(-.05))])
    np.testing.assert_allclose(frame["control"][0], 10.)


def test_lqr_vector_trajectories(engine):
    cfg = dict(A=[[.8, 0],[0,.7]], B=np.eye(2).tolist(), C=[[1.,0.]], D=[[.2,0.]],
               Q=np.eye(2).tolist(), R=np.eye(2).tolist(), ts=.05,
               mode="simulation", x_ref=[[1.,2.],[1.,3.],[1.,3.]], u_eq=[.1,.2])
    res = engine.run_lqr_control(cfg)
    k = np.array(res["design"]["K"])
    x = np.zeros(2)
    for i, ref in enumerate(cfg["x_ref"]):
        u = np.clip(k @ (ref-x) + cfg["u_eq"], 0, 5)
        np.testing.assert_allclose(res["x"][i], x)
        np.testing.assert_allclose(res["inputs"][i], u)
        assert res["y"][i] == pytest.approx(x[0]+.2*u[0])
        x = cfg["A"] @ x + u


def test_ddc_last_step_never_silently_switches_to_prbs(engine):
    with pytest.raises(ValueError, match="Step Response"):
        engine.run_ddc_ncbt(dict(excitation_source="last_step"))


def test_merr_reads_uploaded_data_not_host_path(engine):
    voltage = np.linspace(0, 5, 140)
    cfg = dict(ts=.05, session_duration=10., selection_method="merr",
               merr_static_curve="measured.csv", merr_samples=np.column_stack((voltage, voltage)).tolist())
    result = engine.run_get_model(cfg)
    assert result["settings"]["method"] == "merr"
    assert np.isfinite(result["metrics"]["rrse"])


def test_live_start_offset_and_refinement(engine, monkeypatch):
    cfg = dict(ts=.05, session_duration=12., start_at=.5)
    engine.live_start(cfg)
    result = engine.live_next({})
    assert result["recording"]["time"][0] == .5
    assert result["bands"][0]["start_t"] == .5
    r = engine.run_pareto_analysis(dict(cfg, static_source="sweep", settle_s=3., degree=1))
    monkeypatch.setattr(engine, "run_static_sweep", lambda *a: pytest.fail("repeated static sweep"))
    second = engine.run_pareto_analysis(dict(cfg, recording=r["recording"], static_source="sweep",
                                              static_recording=r["static_curve"], degree=1))
    assert second["static_curve"] == r["static_curve"]


def test_live_pid_export_only_on_request(engine):
    engine.pid_live_start({})
    for _ in range(3):
        chunk = engine.pid_live_step({"steps": 20})
        assert len(chunk["output"]) == 20
        assert "artifacts" not in chunk
    assert len(engine.pid_export({})["output.dat"].splitlines()) == 60


def test_ddc_excitation_and_recorded_cycle(engine):
    cfg = dict(ts=.05, excitation_source="aprbs", seed=40, collect_duration=12)
    first = engine.run_ddc_ncbt(cfg)
    assert len(set(first["collect"]["u"])) > 2
    result = engine.run_ddc_ncbt(dict(ts=.05, excitation_source="recorded", **first["collect"]))
    assert result["collect"] == first["collect"]
    np.testing.assert_allclose(result["rho"], first["rho"])
    assert "control_action.dat" in result["artifacts"]
    assert "excitation.dat" in result["artifacts"]
    timing = json.loads(first["artifacts"]["timing.json"])
    assert timing["excitation"]["parameters"]["seed"] == 40
    assert timing["controller_coefficients"] == first["rho"]
    table = np.loadtxt(io.StringIO(first["artifacts"]["excitation.dat"]))
    np.testing.assert_allclose(table[:, 2], first["collect"]["u"])
    with pytest.raises(ValueError, match="timing"):
        engine.run_ddc_ncbt(dict(ts=.1, excitation_source="recorded", **first["collect"]))


def test_reuse_requires_same_adc_and_timing(engine):
    record = engine._recording({"ts": .05})
    engine.select_board("arduino", adc_profile="performance")
    with pytest.raises(ValueError, match="bench"):
        engine._recording({"recording": record})
    with pytest.raises(ValueError, match="timing"):
        engine._recording(dict(ts=.1, u=record["u"], y=record["y"], time=record["time"]))


@pytest.mark.parametrize("plant,expected", [
    ("rc_two_stage", 3.), ("thermal_rig", 2.4), ("solenoid_hysteresis", 2.)
])
def test_static_monitor_channel(engine, plant, expected):
    engine.select_plant(plant)
    assert engine.plant.static_curve([3.], channel="A1")[0] == pytest.approx(expected)
    with pytest.raises(ValueError, match="unwired"):
        engine.plant.static_curve([3.], channel="A2")


def test_prbs_ddc_desktop_files(engine):
    result = engine.run_ddc_ncbt({"ts": .05})
    table = np.loadtxt(io.StringIO(result["artifacts"]["prbs.dat"]))
    np.testing.assert_allclose(table.T, [result["collect"][key] for key in ("time", "u", "y")])
    assert json.loads(result["artifacts"]["timing.json"])["excitation"]["kind"] == "prbs"


def test_ncbt_matches_published_simulated_rc_cycle(engine):
    cfg = dict(mode="simulation", ts=.01, setpoint=2.5, l=20,
               beta=[[[1], [1, -1]], [[0, 1], [1, -1]]],
               plant_num=[0, .2], plant_den=[1, -.8], num_m=[0, .25], den_m=[1, -.75],
               excitation_source="prbs", seed=1, prbs_bits=7, var_tb=1, ao_min=0, ao_max=4,
               collect_duration=4.335, control_duration=2.)
    result = engine.run_ddc_ncbt(cfg)
    np.testing.assert_allclose(result["collect"]["time"], np.arange(434)*.01)
    np.testing.assert_allclose(result["control"]["time"], np.arange(201)*.01)
    np.testing.assert_allclose(result["rho"], [1.25, -1.])
    np.testing.assert_allclose(result["control"]["measured"], 2.5 * (1 - .75**np.arange(201)))
    np.testing.assert_allclose(result["control"]["applied"][:3], [3.125, 2.96875, 2.8515625])


def test_ddc_automatic_prbs_keeps_complete_design(engine):
    result = engine.run_ddc_ncbt({"ts": .05, "excitation_source": "auto_prbs", "seed": 37})
    assert "prbs_design.json" not in result["artifacts"]
    design = json.loads(result["artifacts"]["timing.json"])["prbs_design"]
    assert design["requested_seed"] == 37
    assert design["analysis_samples"] == design["recorded_samples"] == len(result["collect"]["time"])
    assert design["analysis_samples"] >= 26


def test_model_and_live_exports_reuse_only_the_recorded_samples(engine):
    cfg = dict(ts=.05, session_duration=12., start_at=.5, waveform="aprbs", seed=40)
    record = engine.run_get_model(cfg)["recording"]
    engine.live_start(cfg)
    live = engine.live_next({})["recording"]
    for data, count in ((record, 230), (live, 50)):
        files = engine.model_export({"recording": data})
        meta = json.loads(files["timing.json"])["excitation"]
        assert meta["recorded_samples"] == count
        assert meta["parameters"]["seed"] == 40
        table = np.loadtxt(io.StringIO(files["excitation.dat"]))
        assert table.shape == (count, 4)
        for i, key in enumerate(("time", "requested", "u", "y")):
            np.testing.assert_allclose(table[:, i], data[key])


def test_estimate_rejects_irregular_time(engine):
    data = engine.run_ddc_ncbt({"ts": .05})["collect"]
    with pytest.raises(ValueError, match="timing"):
        engine.estimate_ddc_from_data(dict(ts=.1, u=data["u"], y=data["y"], t=data["time"]))


@pytest.mark.parametrize("kind", ["P", "PI", "PID"])
def test_tuning_matches_desktop_on_identical_samples(engine, kind):
    from pydaq.open_loop_experiment import OpenLoopExperiment

    res = engine.run_step_response(dict(ts=.05, step_time=.5, session_duration=6.,
                                        controller_type=kind, u_init=0., u_final=3.))
    expected = OpenLoopExperiment(save=False).get_parameters(
        res["time"], res["output"], .5, kind, 0., 3., "A0")
    np.testing.assert_allclose([res["zn"][k] for k in ("Kp", "Ki", "Kd")], expected[:3])


def test_no_positive_response_no_fabricated_gain(engine):
    res = engine.run_step_response(dict(ts=.05, step_time=.5, u_init=4., u_final=1.))
    assert res["zn"]["Kp"] == 0
    assert res["zn"]["warnings"]


def test_prbs_design_uses_entered_or_recorded_dynamics(engine, monkeypatch):
    step = engine.run_step_response(dict(ts=.05, step_time=.5, session_duration=6.))
    monkeypatch.setattr(engine, "run_step_response", lambda *_: pytest.fail("unexpected probe"))
    plan = engine.design_auto_prbs(dict(ts=.05, use_last_step=True))
    from pydaq.utils.prbs_step import estimate_step
    fit = estimate_step(step["time"], step["input"], step["output"], transition_time=step["step_time_s"])
    assert plan["tau_s"] == fit.tau
    assert plan["delay_s"] == fit.delay
    assert plan["step_probe"]["output"] == step["output"]
    np.testing.assert_allclose(plan["step_probe"]["model"], fit.predict(np.array(step["time"])))
    manual = engine.design_auto_prbs(dict(ts=.05, tau_s=1., settling_s=4.))
    assert manual["step_probe"] is None
    assert .1 <= manual["selected_bit_s"] <= 1 / 3
    assert manual["recommended_duration"] >= 4.


def test_model_settings_catalog_matches_desktop(engine):
    from pydaq.system_identification import ESTIMATORS
    catalog = engine.model_settings_catalog()
    assert {entry["name"] for entry in catalog["estimators"]} == set(ESTIMATORS)
    assert "frols" in {item["value"] for item in catalog["methods"]}
    assert "aic" in {item["value"] for item in catalog["criteria"]}
    assert "polynomial" in {item["value"] for item in catalog["bases"]}
    permutations = catalog["method_parameters"]["er"]["n_perm"]
    assert permutations["min"] <= permutations["default"] <= permutations["max"]
    json.dumps(catalog)


def test_send_data_channel_and_time_options(engine):
    with pytest.raises(ValueError, match="distinct"):
        engine.run_send_data(dict(output_channels=["D9", "D9 (PWM)"]))
    engine.select_board("nidaq")
    with pytest.raises(ValueError, match="Invalid analog output"):
        engine.run_send_data(dict(output_channels=["Dev1/ao2"]))
    result = engine.run_send_data(dict(save_time=False))
    assert "time.dat" not in result["artifacts"]


def test_session_guards_and_sensor_units(engine):
    with pytest.raises(RuntimeError, match="No active"):
        engine.pid_export({})
    with pytest.raises(ValueError, match="new live session"):
        engine.live_next({})
    with pytest.raises(ValueError, match="after start"):
        engine.live_start(dict(ts=.05, session_duration=5, start_at=5))
    with pytest.raises(ValueError, match="primary sensor"):
        engine.pid_live_start(dict(unit="Speed (rpm)", input_channel="A1"))
    with pytest.raises(ValueError, match="matching"):
        engine.pid_live_start(dict(unit="Speed (rpm)"))
    engine.select_plant("dc_motor")
    engine.pid_live_start(dict(unit="Speed (rpm)", type="P", setpoint=100., kp=.01))
    assert engine.pid_live_step(dict(steps=1))["control"] == [1.]


def test_ddc_rejects_missing_or_mismatched_excitation(engine):
    with pytest.raises(ValueError, match="Upload"):
        engine.run_ddc_ncbt(dict(excitation_source="recorded"))
    engine.run_step_response(dict(ts=.05))
    with pytest.raises(ValueError, match="sampling period"):
        engine.run_ddc_ncbt(dict(ts=.1, excitation_source="last_step"))


def test_measured_thermal_plateau(engine):
    from pydaq.utils.prbs_step import estimate_step
    engine.select_plant("thermal_rig")
    with pytest.raises(ValueError, match="settle"):
        engine.design_auto_prbs(dict(probe_duration=3))
    result = engine.design_auto_prbs(dict(probe_duration=20))
    probe = result["step_probe"]
    fit = estimate_step(probe["time"], probe["input"], probe["output"])
    assert 1.3 < fit.tau < 2.1
    assert result["settling_s"] == pytest.approx(fit.settling_time)
    assert result["tau_s"] == pytest.approx(fit.tau)


def test_incremental_ddc(engine):
    cfg = dict(ts=.05, mode="simulation", plant_num=[0, .25], plant_den=[1, -.75])
    part = engine.ddc_start(cfg)
    assert part["phase"] == "collect" and len(part["collect"]["u"]) < 240
    assert "rho" not in part
    while part["phase"] == "collect":
        part = engine.ddc_next({})
    assert part["phase"] == "estimate" and "rho" not in part
    part = engine.ddc_next({})
    assert part["phase"] == "control" and len(part["control"]["raw"]) < 120
    while part["phase"] != "done":
        part = engine.ddc_next({})
    for block, u, y in [("collect", "u", "y"), ("control", "applied", "measured")]:
        data = part[block]
        np.testing.assert_allclose(data[y][1:], .75*np.array(data[y][:-1]) + .25*np.array(data[u][:-1]))
    with pytest.raises(ValueError, match="G\\(z"):
        engine.ddc_start(dict(cfg, plant_den=[0]))
    assert engine.run_ddc_ncbt(dict(cfg, excitation_source="auto_prbs"))["rho"]


def test_ddc_cycle_uses_shared_output_limits_and_applies_setpoint_to_future_samples(engine):
    config = dict(mode="simulation", plant_num=[0, .2], plant_den=[1, -.8],
                  ts=.05, collect_duration=10, control_duration=1,
                  ao_min=0, ao_max=4, u_min=0, u_max=1.75, setpoint=2.5)
    part = engine.ddc_start(config)
    while part["phase"] != "control":
        part = engine.ddc_next({})
    old = part["control"]["setpoint"].copy()
    part = engine.ddc_next({"setpoint": 3.5})
    while part["phase"] != "done":
        part = engine.ddc_next({})
    assert max(part["collect"]["u"]) == pytest.approx(1.75)
    assert max(part["control"]["applied"]) == pytest.approx(1.75)
    reference = part["control"]["setpoint"]
    assert reference[:len(old)] == [2.5] * len(old)
    assert reference[len(old):] == [3.5] * (len(reference) - len(old))
    assert len(reference) == 21
    with pytest.raises(ValueError, match="safe output"):
        engine.ddc_start(dict(config, u_min=1))


def test_pid_custom_units_match_the_desktop_in_both_directions(engine):
    from pydaq.pid_control import PIDControl

    cfg = dict(unit="Pressure (kPa)", calibration_equation_uv="2*x+5", calibration_equation_vu="(x-5)/2",
               mode="simulation", type="P", kp=1, setpoint=20, ts=.05, numerator="1", denominator="s+.2")
    desktop = PIDControl(1, 0, 0, setpoint=20, numerator="1", denominator="s+.2", period=.05,
                         unit=cfg["unit"], calibration_equation_uv=cfg["calibration_equation_uv"],
                         calibration_equation_vu=cfg["calibration_equation_vu"])
    desktop.simulate_system()
    expected = np.asarray([desktop.update_simulated_system() for _ in range(30)])
    engine.pid_live_start(cfg)
    result = engine.pid_live_step({"steps":30})
    np.testing.assert_allclose(np.column_stack([result[k] for k in ("output","error","setpoint","control")]), expected)


def test_live_pending_samples(engine):
    engine.live_start(dict(ts=.05, session_duration=6, waveform="prbs"))
    partial = engine.live_next(dict(chunk=10))
    assert partial["bands"][-1]["phase"] == "Awaiting fit"
    assert len(partial["recording"]["u"]) == 10
    for _ in range(4):
        fit = engine.live_next(dict(chunk=10, degree=1, out_lag=3))
    assert fit["snapshot"]["end_index"] == 50
    assert fit["kept_model"]["settings"]["out_lag"] == 3
    assert len(engine.live_next(dict(chunk=5))["bands"]) == 3


def test_direct_term_uses_previous_hold_in_feedback(engine):
    cfg = dict(ts=.05, mode="simulation", plant_num=[.15, .1], plant_den=[1, -.75])
    result = engine.run_ddc_ncbt(cfg)
    from scipy.signal import lfilter
    for block, u, y in [("collect", "u", "y"), ("control", "applied", "measured")]:
        data = result[block]
        expected = lfilter(cfg["plant_num"], cfg["plant_den"], data[u])
        if block == "control":
            expected[1:] -= .15 * np.diff(data[u])
            expected[0] = 0
        np.testing.assert_allclose(data[y], expected, atol=1e-12)


def test_change_validation_during_live_session(engine):
    engine.live_start(dict(ts=.05, session_duration=6, waveform="prbs"))
    engine.live_next({})
    result = engine.live_next(dict(train_ratio=.6, window_mode="last_n", window_size=50))
    assert result["bands"][1]["start_t"] == result["recording"]["time"][-20]


def test_tune_cold_recording(engine):
    data = engine.run_step_response({"ts": .05, "session_duration": 6.})
    assert engine.tune_recorded_step(data) == data["zn"]
    assert len(engine.scan_states) == len(data["time"])
    np.testing.assert_allclose(engine.scan_states[-1], engine.plant.state)


def test_high_order_iir_remains_stable(engine):
    from scipy.signal import sosfilt
    engine.select_plant("solenoid_hysteresis")
    cfg = dict(kind="iir", mode="lowpass", order=31, cutoff=[15.])
    result = engine.run_get_data(dict(ts=.004, session_duration=1.4, filter=cfg))
    filtered = np.array(result["channels_filtered"]["A0"])
    assert np.all(np.abs(filtered) < 5)
    assert result["bode"]["mag_lin"][0] == pytest.approx(1)
    assert result["bode"]["taps"] == 32
    sos = np.loadtxt(io.StringIO(result["artifacts"]["filter_sos.dat"]), delimiter=",")
    np.testing.assert_allclose(sosfilt(sos, result["channels"]["A0"]), filtered)


@pytest.mark.parametrize("kind", ["fir", "iir"])
def test_acquisition_spectra_match_desktop(engine, kind):
    result = engine.run_get_data({
        "ts": 0.01, "session_duration": 1.0, "channels": ["A0", "A1"],
        "filter": {"kind": kind, "order": 4, "cutoff": [10.0]},
    })
    spectra = result["freq_response"]
    np.testing.assert_allclose(spectra["freq_hz"], np.fft.rfftfreq(101, 0.01)[:50])
    for key, source in [("orig", "channels"), ("filt", "channels_filtered")]:
        for channel, samples in result[source].items():
            expected = np.abs(np.fft.fft(samples)[:50])
            if kind == "fir" and expected.max():
                expected *= 100 / expected.max()
            np.testing.assert_allclose(spectra[key + "_mag"][channel], expected, atol=1e-12)
            db = 20 * np.log10(np.maximum(expected, 1e-12))
            np.testing.assert_allclose(spectra[key + "_db"][channel], db, atol=1e-8)


def test_result_diagnostics_share_desktop_validation_and_bounds(engine):
    from sysidentpy.residues.residues_correlation import compute_cross_correlation, compute_residues_autocorrelation

    recording = engine.run_get_model(dict(ts=.05, session_duration=20))["recording"]
    for degree in (1, 2):
        fit = engine.run_get_model(dict(recording=recording, train_ratio=.7, degree=degree, out_lag=3, inp_lag=2))
        assert fit["time_valid"] == recording["time"][283:]
        assert fit["y_valid"] == recording["y"][283:]
        assert bool(fit["hz_latex"]) == (degree == 1)
        assert all(line in fit["report_md"] for line in fit["equation_texts"][1:])
        y, pred, u = [np.asarray(fit[key])[:, None] for key in ("y_valid", "yhat_valid", "u_valid")]
        for key, result in [("autocorr", compute_residues_autocorrelation(y, pred)),
                            ("crosscorr", compute_cross_correlation(y, pred, u))]:
            np.testing.assert_allclose(fit[key]["values"], result[0])
            assert fit[key]["conf"] == pytest.approx(abs(result[1]))


@pytest.mark.parametrize("change", ["plant", "board", "reset"])
def test_compare_on_original_after_bench_change(engine, monkeypatch, change):
    original = engine.run_get_model(dict(ts=.05, session_duration=20, train_ratio=.65, out_lag=3))
    settings = dict(train_ratio=.8, degree=2, inp_lag=5, out_lag=4)
    expected = engine.compare_models(settings)
    if change == "plant":
        engine.select_plant("thermal_rig")
    elif change == "board":
        engine.select_board("nidaq")
    else:
        engine.reset_plant()
    plant_state = engine.plant.state.copy()
    monkeypatch.setattr(engine, "_run_plant_series", lambda *a, **k: pytest.fail("Unexpected acquisition"))
    comparison = engine.compare_models(settings)
    np.testing.assert_array_equal(engine.plant.state, plant_state)
    assert comparison == expected
    assert comparison["time"] == original["recording"]["time"][265:]
    assert comparison["measured"] == original["recording"]["y"][265:]
    assert [row["lag"] for row in comparison["rows"]] == [3, 5]
    assert [row["description"] for row in comparison["rows"]] == [
        f"FROLS · AIC · Polynomial · LeastSquares · lag {n}" for n in (3, 5)]
    assert [row["score"] for row in comparison["rows"]] == [f"{row['rrse']:.5g}" for row in comparison["rows"]]
    assert len(engine.model_history) == 1
    for row in comparison["rows"]:
        y = np.asarray(comparison["measured"])
        assert row["rrse"] == pytest.approx(np.linalg.norm(y - row["prediction"]) / np.linalg.norm(y - y.mean()))


@pytest.mark.parametrize("basis", ["polynomial", "bilinear", "fourier", "bernstein", "legendre"])
def test_saved_candidate_preserves_predictions_without_refitting(engine, monkeypatch, basis):
    saved = engine.run_get_model(dict(ts=.05, session_duration=20, degree=2, basis=basis))
    monkeypatch.setattr(engine, "_model", lambda *a: pytest.fail("Do not re-fit a saved candidate"))
    result = engine.compare_models({"saved_model": saved["syspy_b64"]})
    assert result["rows"][1]["label"] == "Saved .syspy"
    np.testing.assert_allclose(result["rows"][0]["prediction"], result["rows"][1]["prediction"])


@pytest.mark.parametrize("invalid", ["", "invalid data", "YWJj", "Y2J1aWx0aW5zCnByaW50Ci4="])
def test_invalid_saved_candidate_is_not_executed(engine, invalid):
    engine.run_get_model(dict(ts=.05, session_duration=20))
    with pytest.raises(ValueError, match="syspy"):
        engine.compare_models({"saved_model": invalid})


def test_offline_saved_models_use_common_partition(engine):
    source = engine.run_get_model(dict(ts=.05, session_duration=20, out_lag=5))
    saved = {"name": "candidate.syspy", "content": source["syspy_b64"]}
    cfg = dict(recording=source["recording"], budget=1, saved_models=[saved, saved])
    ranked = engine.run_offline_search(cfg)
    assert len(ranked["candidates"]) == 2
    assert sum(row["method"] == "syspy" for row in ranked["candidates"]) == 1
    external = engine.run_offline_search(dict(cfg, methods=[]))
    assert external["winner"]["label"] == "candidate.syspy"
    assert external["winner"]["out_lag"] == 5


@pytest.mark.parametrize("family", ["arduino", "nidaq"])
@pytest.mark.parametrize("kind", ["sine", "square", "prbs", "aprbs", "chirp", "multisine",
                                  "band_limited_noise", "ternary", "double_pulse"])
def test_generation_source_matches_desktop(engine, family, kind):
    pytest.importorskip("PySide6")
    from pydaq.guis.signal_generation_sources import default_source_parameters, generate_source_waveform

    engine.select_board(family, **({"device": "Dev2"} if family == "nidaq" else {}))
    bounds = (0, 5) if family == "arduino" else (-10, 10)
    cfg = dict(ts=.05, duration=6.03, kind=kind)
    defaults = default_source_parameters(kind, .05, 6.03, bounds)
    result = engine.preview_signal_source(cfg)
    assert result["params"] == defaults
    changes = dict(sine={"phase": 45}, square={"duty": 20}, chirp={"sweep": "logarithmic"},
                   double_pulse={"lead": .25}).get(kind, {"seed": 41})
    edited = engine.preview_signal_source(dict(cfg, params=changes))
    expected, _ = generate_source_waveform(kind, .05, 6.03, bounds, changes, arduino=family == "arduino")
    np.testing.assert_allclose(edited["u"], expected, atol=1e-12)


@pytest.mark.parametrize("duration,seed", [(6.03, 37), (9.04, 51)])
@pytest.mark.parametrize("kind", ["aprbs", "multisine", "band_limited_noise", "ternary"])
def test_applied_excitation_across_operations(engine, duration, seed, kind):
    cfg = dict(ts=.05, duration=duration, kind=kind, params=dict(seed=seed))
    preview = engine.preview_signal_source(cfg)
    expected = np.array(preview["u"])
    assert 24 <= len(expected) <= int(duration / .05)
    np.testing.assert_allclose(preview["mag"], 2 * np.abs(np.fft.rfft(expected))[1:] / len(expected), atol=1e-12)
    experiment = dict(ts=.05, session_duration=duration, stimulus=dict(kind=kind, params=preview["params"]))
    np.testing.assert_allclose(engine.preview_step_stimulus(experiment)["input"], expected)
    np.testing.assert_allclose(engine.run_step_response(experiment)["input"], expected[:-1])
    settings = dict(ts=.05, excitation=kind, session_duration=duration, source_params=preview["params"])
    recording = engine.prepare_offline_recording(settings)
    np.testing.assert_allclose(recording["u"], expected)
    assert recording["excitation_metadata"]["parameters"]["seed"] == seed


def test_prbs_import_and_reuse_do_not_probe_again(engine, monkeypatch):
    with pytest.raises(ValueError, match="Step Response"):
        engine.design_auto_prbs(dict(use_last_step=True))
    plan = engine.design_auto_prbs(dict(ts=.05, ao_min=0., ao_max=5.))
    step = plan["step_probe"]
    engine.last_step = dict(step, stimulus_kind="step")
    monkeypatch.setattr(engine, "_probe_step", lambda *_: pytest.fail("unexpected probe"))
    files = {f"{key}.dat": "\n".join(map(str, step[key])) for key in ["time", "input", "output"]}
    from pydaq.utils.prbs_step import estimate_step
    legacy = engine.design_auto_prbs(dict(ts=.05, step_files=files))
    assert legacy["tau_s"] == pytest.approx(estimate_step(step["time"], step["input"], step["output"]).tau)
    files["timing.json"] = json.dumps(dict(valid=True, complete=True, unit="s", channels=["A0"],
                                           samples=len(step["time"]), step_time_s=step["step_time_s"]))
    saved = engine.design_auto_prbs(dict(ts=.05, step_files=files))
    last = engine.design_auto_prbs(dict(ts=.05, use_last_step=True))
    for key in ["tau_s", "settling_s", "var_tb", "prbs_bits"]:
        assert saved[key] == pytest.approx(last[key])
        assert saved[key] == pytest.approx(plan[key])
    with pytest.raises(ValueError, match="timing"):
        engine.design_auto_prbs(dict(step_files={**files, "timing.json": "{}"}))
    with pytest.raises(ValueError, match="output.dat"):
        engine.design_auto_prbs(dict(step_files={}))


def test_automatic_uno_probe_uses_confirmed_pairs_and_its_own_10ms_clock(engine):
    cfg = dict(ts=.05, ao_min=0., ao_max=5., session_duration=10., output_channel="D3", input_channel="A0")
    plan = engine.design_auto_prbs(cfg)
    trace = plan["step_probe"]
    # Stock v0.0.9 on the deterministic UNO/RC fixture: a 10 ms probe precedes the 50 ms experiment.
    np.testing.assert_allclose(trace["time"], np.arange(1, 267)/100)
    np.testing.assert_array_equal(np.flatnonzero(np.diff(trace["input"]))+1, [33])
    assert plan["tau_s"] == pytest.approx(.51321194795, abs=2e-5)
    assert plan["settling_s"] == pytest.approx(1.7708093881, abs=.0002)
    assert (plan["prbs_bits"], plan["var_tb"], plan["timing"]["keep"]["ts"]) == (6, 2, .05)


def test_fixed_identification_keeps_probe_state_and_exports_original_confirmed_scans(engine):
    import hashlib

    cfg = dict(ts=.05, session_duration=10, ao_min=0., ao_max=5., output_channel="D3", input_channel="A0",
               seed=100, train_ratio=.7, degree=2, inp_lag=3, out_lag=3, num_info_values=6, ext_lsq=False,
               identification_probe=True)
    design = engine.design_auto_prbs(cfg)
    result = engine.run_get_model(dict(cfg, paired_arduino=True, resume_prbs_probe=True,
                                       prbs_bits=design["prbs_bits"], var_tb=design["var_tb"]))
    record = result["recording"]
    raw = record["raw"]
    np.testing.assert_allclose(raw["time"], np.arange(1, 201)*.05)
    # Stock v0.0.9, virtual UNO, seeded RC circuit: every confirmed PWM command and ADC reading.
    for key, scale, digest in (
        ("u", 51, "70a2402316de9bcd4764c17db6bbdcc3d51df22a672ef7cc53b2cf89aee99ba7"),
        ("y", 1023/5, "0d0c525dcad3a7a4f5fa3f65ee81f684ae5602c3eefe7fcb0a70481b447b9ca5"),
    ):
        data = np.rint(np.array(raw[key])*scale).astype("<u2").tobytes()
        assert hashlib.sha256(data).hexdigest() == digest
    assert record["time"] == raw["time"][:-1] and record["u"] == raw["u"][1:] and record["y"] == raw["y"][:-1]
    assert result["metrics"]["rrse"] == pytest.approx(.05946, abs=5e-6)
    assert "139 training samples · 57 validation samples" in result["report_md"]
    assert hashlib.sha256(result["report_md"].encode()).hexdigest() == (
        "f3c0ccf16a9c1297ee7a85a11b74025c48f7281eb3fd24125aa8059c0b9dab8b")
    written = engine.model_export({"recording": record})
    for key, name in [("u","input"), ("y","output"), ("time","time")]:
        np.testing.assert_allclose(np.loadtxt(io.StringIO(written[name+".dat"])), raw[key])


def test_virtual_firmware_supports_verified_legacy_version_and_detects_the_model(engine):
    old = engine.virtual_device_check(dict(device="COM1", fault="legacy_firmware"))
    assert old["ok"] and old["version"] == "PYDAQ3" and old["board_model"] == "Arduino Uno"
    assert "ADC profiles" in old["message"]
    mega = engine.virtual_device_check(dict(device="COM3"))
    assert mega["board_model"] == "Arduino Mega 2560"
    assert engine.virtual_device_check(dict(device="COM1", fault="legacy_firmware", upload=True))["version"] == "PYDAQ4"


def test_live_arduino_chunks_continue_the_calibrated_recording_without_dropping_or_duplicating_edges(engine):
    from virtual_lab.sim_web.engine import WebSessionEngine
    cfg = dict(ts=.05, session_duration=10, ao_min=0., ao_max=5., seed=100, excitation="prbs",
               input_channel="A0", output_channel="D3", identification_probe=True, resume_prbs_probe=True,
               paired_arduino=True, prbs_bits=6, var_tb=2, degree=2, inp_lag=3, out_lag=3)
    reference = WebSessionEngine()
    reference.design_auto_prbs(cfg)
    fixed = reference.prepare_offline_recording(cfg)
    engine.design_auto_prbs(cfg)
    engine.live_start(dict(cfg, continuous=True))
    for chunk in [1, 12, 7, 30, 25, 3]:
        live = engine.live_next(dict(chunk=chunk))["recording"]
        count = len(live["u"])
        for key in ["u", "time", "y", "requested"]:
            assert live[key] == fixed[key][:count]


def test_pareto_partition_uses_entered_chronological_shares(engine):
    ts = .05
    record = engine.prepare_offline_recording(dict(ts=ts, session_duration=10, excitation="prbs", seed=100))
    cfg = dict(recording=record, count=4, static_source="theoretical", shares=[55, 20, 25], degree=2)
    result = engine.run_pareto_analysis(cfg)
    assert result["test_start"] == 150 and result["counts"] == [110, 40, 50]
    report = result["report"]
    assert report["schema"] == "pydaq-pareto-v1"
    assert report["partitions"]["validation"] == [110,150] and report["partitions"]["test"] == [150,200]
    assert report["front"] == list(result["front_indices"]) and len(report["models"]) == len(result["points"])
    assert all(len(p["terms"]) == len(p["coefficients"]) for p in report["models"])
    for item, fit in zip(report["models"], result["points"]):
        np.testing.assert_allclose(item["costs"], [fit["dynamic_rrse"], fit["static_rmse"]])

    with pytest.raises(ValueError, match="positive"):
        engine.run_pareto_analysis(dict(cfg, shares=[90, 20, -10]))


def test_incremental_prbs_probe_cancel_and_timing(engine):
    cfg = dict(ts=.05, ao_min=1., ao_max=4., session_duration=1.)
    first = engine.prbs_probe_start(cfg)
    assert 0 < len(first["time"]) < first["limit"]
    engine.prbs_probe_cancel({})
    with pytest.raises(ValueError, match="active"):
        engine.prbs_probe_next({})
    state = engine.rng.bit_generator.state
    progress = engine.prbs_probe_start(cfg)
    while "plan" not in progress:
        progress = engine.prbs_probe_next({})
    plan = progress["plan"]
    assert plan["timing"]["reason"]
    assert plan["timing"]["suggested"]["duration"] > 1
    assert plan["timing"]["keep"]["duration"] == 1
    engine.rng.bit_generator.state = state
    assert plan["step_probe"] == engine.design_auto_prbs(cfg)["step_probe"]
    fast = engine.design_auto_prbs(dict(ts=.15, session_duration=1, tau_s=.3, settling_s=2))
    assert fast["timing"]["suggested"]["ts"] < .15


def test_ddc_uses_confirmed_prbs_timing_without_second_probe(engine, monkeypatch):
    cfg = dict(ts=.05, excitation_source="auto_prbs", session_duration=12.,
               min_period_samples=26, ao_min=1., ao_max=4.)
    design = engine.design_auto_prbs(cfg)
    timing = design["timing"]["suggested"]
    monkeypatch.setattr(engine, "_probe_step", lambda *_: pytest.fail("unexpected probe"))
    result = engine.run_ddc_ncbt(dict(cfg, ts=timing["ts"], collect_duration=timing["duration"],
                                     confirmed_prbs={**design, **timing}))
    from pydaq.utils.timing import sample_count
    assert len(result["collect"]["time"]) == sample_count(timing["duration"], timing["ts"])
    assert json.loads(result["artifacts"]["timing.json"])["prbs_design"]["register_bits"] == timing["bits"]


def test_signal_defaults_follow_ni_output_range(engine):
    for device, levels in [("Dev1", [0, 5]), ("Dev2", [-10, 10])]:
        engine.select_board("nidaq", device=device)
        wave = engine.preview_signal_source(dict(ts=.05, duration=4, kind="square"))
        assert sorted(set(wave["u"])) == levels
        assert wave["u"] == wave["applied"]


def test_step_timing_and_optional_tuning(engine):
    cfg = dict(ts=.05, session_duration=6, step_time=.51, input_channel="A0")
    result = engine.run_step_response(dict(cfg, calculate_pid=False))
    assert result["zn"] is None
    timing = json.loads(result["artifacts"]["timing.json"])
    assert timing["step_time_s"] == pytest.approx(.55)
    assert timing["channels"] == ["A0"] and timing["valid"] and timing["complete"]
    assert timing["samples"] == len(result["output"])
    imported = engine.design_auto_prbs(dict(ts=.05, step_files=result["artifacts"]))
    assert result["settling_s"] == pytest.approx(imported["settling_s"])
    tuned = engine.tune_recorded_step(result)
    assert tuned["L"] > 0 and tuned["Kp"] == pytest.approx(1.2*tuned["tau"]/tuned["K"]/tuned["L"])


def test_live_cadence_changes_apply_to_next_window(engine):
    engine.live_start(dict(ts=.1, session_duration=15, update_every=25))
    assert engine.live_next({})["snapshot"]["end_index"] == 50
    result = engine.live_next(dict(update_every=20, window_mode="last_n", window_size=55))
    assert result["snapshot"]["end_index"] == 70
    assert result["snapshot"]["start_index"] == 15
    assert result["kept_model"]["time_valid"][-1] == pytest.approx(6.9)


def test_pareto_setup_previews_without_collecting(engine, monkeypatch):
    monkeypatch.setattr(engine, "_recording", lambda *_: pytest.fail("collected data"))
    cfg = dict(method="ails", source="poly", low=0, high=5, points=6, coefficients=[0, .5],
               gain=True, count=10, preview=6, measurements="0,0\n1,.5\n2,1\n3,1.5")
    preview = engine.preview_pareto_setup(cfg)
    assert preview["agreement"]["rmse"] == 0
    assert preview["validation"] == [1, 4]
    assert preview["curve"]["gain"] == [.5] * 6
    with pytest.raises(ValueError):
        engine.preview_pareto_setup(dict(cfg, method="merr", source="imported", file="u,y\n1,2"))
    with pytest.raises(ValueError):
        engine.preview_pareto_setup(dict(cfg, low=6))
    with pytest.raises(ValueError):
        engine.preview_pareto_setup(dict(cfg, count=8))


def test_static_sweep_uses_measured_settling_time_for_automatic_holds(engine, monkeypatch):
    from types import SimpleNamespace
    from pydaq.utils.static_identification import StaticSweepSettings

    seen = []
    def probe(cfg, ts, low, high):
        seen.append((ts, low, high))
        return [], [], [], SimpleNamespace(settling_time=.75)

    monkeypatch.setattr(engine, "_probe_step", probe)
    result = engine.run_static_sweep(dict(ts=.05, auto_hold=True, points=5, return_sweep=False, output_channel="D3 (PWM)"))
    expected = StaticSweepSettings().with_settling_time(.75, .05)
    assert seen == [(.05, 0., 5.)]
    assert result["settings"]["min_hold"] == expected.min_hold
    assert result["settings"]["max_hold"] == expected.max_hold


def test_static_arduino_waits_for_confirmed_pwm_before_accepting_a_plateau(engine):
    # Published v0.0.9, deterministic UNO/RC fixture, default ten ascending points.
    args = dict(ts=.05, max_hold=8, points=10, return_sweep=False, output_channel="D3", input_channel="A0")
    report = engine.static_start(args)
    commands = []
    while True:
        commands.extend(report["trace"]["input"])
        if report["done"]:
            break
        report = engine.static_next({})
    assert len(commands) == 480
    assert list(np.flatnonzero(np.diff(commands)) + 1) == [21, 71, 124, 176, 225, 275, 327, 380, 431]
    assert report["result"]["ascending"]["y"][0] == pytest.approx(.001086130118388183)


@pytest.mark.parametrize("return_sweep", [False, True])
def test_static_sweep_streams_the_actual_held_and_measured_history(engine, return_sweep):
    cfg = dict(ts=.05, points=5, return_sweep=return_sweep, output_channel="D3 (PWM)")
    shot = engine.static_start(cfg)
    chunks = []
    while True:
        t, u, y = (shot["trace"][k] for k in ("time", "input", "output"))
        assert len(t) == len(u) == len(y) > 0
        chunks.extend(zip(t, u, y))
        if shot["done"]:
            break
        shot = engine.static_next({})
    times, commands, readings = np.array(chunks).T
    np.testing.assert_allclose(times, (np.arange(times.size) + 1) * cfg["ts"])
    assert len(np.unique(commands)) == cfg["points"]
    assert np.ptp(readings) > 1 and not np.array_equal(commands, readings)
    sweep = shot["result"]
    assert len(sweep["points"]) == (9 if return_sweep else 5)

    files = engine.static_export(dict(sweep=sweep, time=times, input=commands, output=readings, period=cfg["ts"]))
    np.testing.assert_array_equal(np.loadtxt(io.StringIO(files["static_sweep.dat"])), chunks)
    assert ("static_curve_descending.dat" in files) == return_sweep
    for branch in (["ascending", "descending"] if return_sweep else ["ascending"]):
        curve = np.loadtxt(io.StringIO(files[f"static_curve_{branch}.dat"]))
        np.testing.assert_array_equal(curve, np.column_stack((sweep[branch]["u"], sweep[branch]["y"])))
    timing = json.loads(files["timing.json"])
    assert timing["samples"] == len(chunks) and timing["valid"]
    report = timing["static_sweep"]
    assert report["complete"] and report["period_s"] == cfg["ts"]
    assert report["points"] == sweep["points"]


@pytest.mark.parametrize("plant", ["solenoid_hysteresis", "thermal_rig"])
def test_incremental_sweep_only_publishes_complete_branches(engine, plant):
    engine.select_plant(plant)
    cfg = dict(points=6, return_sweep=True)
    with pytest.raises(ValueError):
        engine.static_start(dict(cfg, u_min=4., u_max=3.))
    progress = engine.static_start(cfg)
    while progress["direction"] != "descending":
        progress = engine.static_next({})
    engine.static_cancel({})
    assert engine.last_static_sweep is None
    with pytest.raises(ValueError, match="active"):
        engine.static_next({})
    result = engine.run_static_sweep(cfg)
    assert len(result["points"]) == 11
    assert result["ascending"]["u"] == result["descending"]["u"][::-1]
    assert all(point["samples"] > 1 for point in result["points"])


def test_pareto_diagnostics_refinement_and_test_reuse(engine):
    cfg = dict(ts=.05, session_duration=16., degree=1, method="merr")
    first = engine.run_pareto_analysis(cfg)
    index = first["suggestion"]
    assert index in first["front_indices"]
    fit = engine.pareto_inspect(dict(index=index))
    assert fit["metrics"]["rrse"] == first["points"][index]["dynamic_rrse"]
    assert fit["yhat_valid"] == first["points"][index]["prediction"]
    assert fit["autocorr"]["values"] and fit["terms"]
    refined = engine.run_pareto_analysis(dict(cfg, recording=first["recording"], method="ails",
                                               refine_index=index, count=10))
    assert refined["refined_from"] == index
    assert not refined["tested"]
    winner = refined["suggestion"]
    tested = engine.pareto_test(dict(index=winner))
    assert len(tested["prediction"]) == len(tested["time"]) == len(tested["measured"])
    repeated = engine.run_pareto_analysis(dict(cfg, recording=first["recording"]))
    assert repeated["tested"]
    with pytest.raises(ValueError, match="already"):
        engine.pareto_test(dict(index=index))


@pytest.mark.parametrize("mode", ["simulation", "hardware"])
def test_pid_desktop_recording(engine, mode):
    limits = engine.pid_live_start(dict(mode=mode, ts=.01, setpoint=100., type="P"))
    first = engine.pid_live_step(dict(steps=4))
    assert first["control"] == [limits["maximum"]] * 4
    engine.pid_live_update(dict(type="PI", setpoint=-100.))
    assert engine.pid_live_step(dict(steps=3))["control"] == [limits["minimum"]] * 3
    files = engine.pid_export(dict(desktop=True))
    for name in ("time", "measurement", "tracking_error", "control_action", "setpoint"):
        assert len(files[name + ".dat"].splitlines()) == 7
    assert json.loads(files["timing.json"])["source"] == "simulation"
    np.testing.assert_allclose(np.loadtxt(io.StringIO(files["time.dat"])), np.arange(7) * .01)


def test_lqr_design_checks_costs_and_dimensions(engine):
    config = dict(A=np.eye(2)*.5, B=np.eye(2), C=np.eye(2), D=np.zeros((2, 2)),
                  Q=np.eye(2), R=np.eye(2))
    design = engine.design_lqr(config)
    assert design["stable"] and np.shape(design["K"]) == (2, 2)
    for key, value, message in (("D", [[0]], "dimensions"), ("Q", [[1, 0], [0, -1]], "semidefinite"),
                                ("R", [[1, 1], [0, 1]], "symmetric"), ("R", [[1, 0], [0, 0]], "positive definite")):
        with pytest.raises(ValueError, match=message):
            engine.design_lqr({**config, key: value})


def test_lqr_free_output_is_not_limited_to_the_arduino_range(engine):
    cfg = dict(A=[[.976745, .012426], [.124256, .749233]],
               B=[[.009882, .000948], [.000654, .125858]],
               C=np.eye(2), Q=np.eye(2), R=np.eye(2), x_ref=[20,20],
               ts=.05, session_duration=3., mode="simulation")
    bounded = engine.run_lqr_control(dict(cfg, output_mode="arduino_pwm"))
    free = engine.run_lqr_control(dict(cfg, output_mode="free"))
    first = np.array(free["design"]["K"]) @ cfg["x_ref"]
    assert max(first) > 5
    np.testing.assert_allclose(free["inputs"][0], first)
    np.testing.assert_allclose(bounded["inputs"][0], np.clip(first, 0, 5))


def test_lqr_matrix_outputs(engine):
    result = engine.run_lqr_control(dict(A=np.eye(2)*.5, B=np.eye(2), C=np.eye(2), D=np.eye(2)*.1,
                                         Q=np.eye(2), R=np.eye(2), mode="simulation", x_ref=[1., 2.]))
    np.testing.assert_allclose(result["outputs"], np.array(result["x"]) + .1*np.array(result["inputs"]))


def test_lqr_matches_published_simulation_endpoints(engine):
    cfg = dict(A=[[.976745, .012426], [.124256, .749233]],
               B=[[.009882, .000948], [.000654, .125858]], C=np.eye(2),
               Q=np.eye(2), R=np.eye(2), x_ref=[1, 2], u_eq=[0, 0],
               ts=.05, session_duration=3., mode="simulation")
    result = engine.run_lqr_control(cfg)
    np.testing.assert_allclose(result["time"], np.arange(61) * .05)
    # Published v0.0.9 AppImage: first nonzero rows, exported to six decimals.
    np.testing.assert_allclose(result["x"][:3], [[0, 0], [.003784, .088301],
                                                 [.008533, .152457]], atol=5e-7)
    np.testing.assert_allclose(result["inputs"][0], [.315813, .699948], atol=5e-7)


def test_lqr_recording_uses_visible_prefix(engine):
    cfg = dict(A=np.eye(2)*.5, B=np.eye(2), C=np.eye(2), D=np.eye(2)*.1,
               Q=np.eye(2), R=np.eye(2), mode="simulation", x_ref=[[1, 2], [2, 3], [3, 4]], u_eq=[.1, .2])
    result = engine.run_lqr_control(cfg)
    np.testing.assert_allclose(result["x_ref"], [*cfg["x_ref"], cfg["x_ref"][-1]])
    np.testing.assert_allclose(result["u_eq"], [[.1, .2]] * 4)
    files = engine.lqr_export(dict(shown=2))
    for name, key in (("control", "inputs"), ("states", "x"), ("error", "state_error"), ("output", "outputs")):
        np.testing.assert_allclose(np.loadtxt(io.StringIO(files[name + ".dat"]), delimiter=","), result[key][:2])
    assert not json.loads(files["timing.json"])["complete"]


def test_ddc_can_stop_before_estimation_and_reuse_sources(engine, monkeypatch):
    with pytest.raises(ValueError, match="Step Response"):
        engine.ddc_start(dict(ts=.05, excitation_source="last_step"))
    sample = engine.run_ddc_ncbt(dict(ts=.05))["collect"]
    engine.last_step = dict(input=sample["u"], output=sample["y"], time=sample["time"], stimulus_kind="step")
    from pydaq.data_driven_control import DataDrivenControl

    def fail(*args, **kwargs):
        raise ValueError("Estimation failed")

    monkeypatch.setattr(DataDrivenControl, "tune_ncbt_open_loop", fail)
    for source in ("last_step", "recorded"):
        stage = engine.ddc_start(dict(sample, ts=.05, excitation_source=source))
        assert stage == dict(phase="estimate", collect=sample)
    with pytest.raises(ValueError, match="Estimation failed"):
        engine.ddc_next({})


@pytest.mark.parametrize("plant", ["thermal_rig", "solenoid_hysteresis"])
def test_ddc_phase_clocks_and_stop(engine, plant):
    engine.select_plant(plant)
    cfg = dict(ts=.05, collect_duration=12., control_duration=1.)
    first = engine.ddc_start(cfg)
    second = engine.ddc_next({})
    size = len(first["collect"]["time"])
    assert size < len(second["collect"]["time"])
    partial = engine.ddc_export(dict(collection=size, control=0))
    assert len(partial["prbs.dat"].splitlines()) == size + 1
    info = json.loads(partial["timing.json"])
    assert not info["collection"]["complete"]
    assert info["excitation"]["recorded_samples"] == size
    assert info["controller_coefficients"] is None
    sample = engine.ddc_start(cfg)
    while sample["phase"] != "control":
        sample = engine.ddc_next({})
    count = len(sample["control"]["time"])
    assert len(engine.ddc_next({})["control"]["time"]) > count
    files = engine.ddc_export(dict(collection=len(sample["collect"]["time"]), control=count))
    timing = json.loads(files["timing.json"])
    assert timing["collection"]["complete"]
    assert not timing["control"]["complete"]
    assert timing["control"]["samples"] == count
    assert timing["controller_coefficients"] == sample["rho"]
    np.testing.assert_allclose(np.loadtxt(io.StringIO(files["time.dat"])), sample["control"]["time"])
    np.testing.assert_allclose(np.loadtxt(io.StringIO(files["control_action.dat"]))[:, 0], sample["control"]["applied"])
    for phase in ("collection", "control"):
        clock = timing[phase]
        assert clock["requested_s"] == .05
        assert clock["source"] == "simulation"
        assert clock["write_time_s"][0] == 0.
        np.testing.assert_allclose(clock["write_time_s"], np.arange(clock["samples"]) * .05)
    complete = engine.run_ddc_ncbt(cfg)
    assert json.loads(complete["artifacts"]["timing.json"])["control"]["complete"]


@pytest.mark.parametrize("family,device,fault", [
    ("arduino", "COM3", "disconnected"), ("nidaq", "Dev2", "driver_missing"),
])
def test_diagnostic_port_is_independent_of_experiment(engine, family, device, fault):
    engine.select_board(family)
    original = engine.board
    assert not engine.virtual_device_check(dict(device=device, fault=fault))["ok"]
    assert engine.virtual_device_check(dict(device=device))["ok"]
    if family == "arduino":
        assert engine.virtual_device_check(dict(device=device, upload=True, fault="missing_firmware"))["ok"]
    assert engine.board is original
    assert engine.check_firmware()["ok"]


def test_pareto_curve_sources_and_preview_limits(engine):
    cfg = dict(method="ails", low=0, high=5, points=6, count=10, preview=6, allow_sweep=True)
    check = engine.preview_pareto_setup
    plant = check(dict(cfg, source="theoretical"))["curve"]
    assert check(dict(cfg, source="stored", stored=plant))["curve"] == plant
    table = "\n".join(f"{x} {y}" for x, y in zip(plant["u"], plant["y"]))
    imported = check(dict(cfg, source="imported", filename="RC bench.dat", file=table))["curve"]
    assert imported == dict(plant, source="Imported", description="RC bench.dat")
    with_gain = dict(imported, gain=[.5] * len(plant["u"]))
    assert check(dict(cfg, source="stored", stored=with_gain, gain=True))["curve"] == with_gain
    assert check(dict(cfg, source="sweep"))["curve"] is None
    for source, extra, message in [
        ("stored", dict(stored=plant, gain=True), "gain column"),
        ("imported", {}, "Choose a file"),
        ("sweep", dict(allow_sweep=False), "cannot measure"),
        ("sweep", dict(tolerance=0), "tolerance"),
        ("sweep", dict(tolerance=float("nan")), "tolerance"),
        ("sweep", dict(tolerance=2.001), "tolerance"),
        ("sweep", dict(branch="descending", return_sweep=False), "return sweep"),
        ("stored", dict(stored=None), "measured branch"),
        ("theoretical", dict(preview=1), "weights"),
        ("unknown", {}, "curve source"),
    ]:
        with pytest.raises(ValueError, match=message):
            check(dict(cfg, source=source, **extra))
    with pytest.raises(ValueError, match="distinct applied levels"):
        engine.static_start(dict(points=6, u_min=0., u_max=.001))


def test_unavailable_results_and_invalid_recordings(engine):
    with pytest.raises(ValueError, match="before inspecting"):
        engine.pareto_inspect({})
    with pytest.raises(ValueError, match="before comparing"):
        engine.compare_models({})
    with pytest.raises(RuntimeError, match="Run LQR"):
        engine.lqr_export({})
    with pytest.raises(RuntimeError, match="No NCbT"):
        engine.ddc_export({})
    with pytest.raises(ValueError, match="equally sized"):
        engine.run_get_model(dict(u=[1], y=[1, 2]))
    with pytest.raises(ValueError, match="after start"):
        engine.run_get_model(dict(u=[1], y=[1]))
    with pytest.raises(ValueError, match="24 samples"):
        engine.run_get_model(dict(ts=.05, session_duration=.5))
    cfg = dict(ts=.05, u=[0, 1] * 60, y=[1, 0] * 60)
    for extra, error in [(dict(budget=0), "at least"), (dict(budget=65), "at most"),
                         (dict(inp_lag_min=3, inp_lag_max=1), "range")]:
        with pytest.raises(ValueError, match=error):
            engine.run_offline_search({**cfg, **extra})


def test_incompatible_lqr_channels_and_export_bounds(engine):
    cfg = dict(A=[[.8]], B=[[.2]], C=[[1]], Q=[[1]], R=[[1]], mode="simulation", x_ref=[1.])
    with pytest.raises(ValueError, match="B dimensions"):
        engine.design_lqr(dict(cfg, B=[.2]))
    with pytest.raises(ValueError, match="finite"):
        engine.design_lqr(dict(cfg, A=[[np.nan]]))
    with pytest.raises(ValueError, match="one actuator"):
        engine.run_lqr_control(dict(cfg, mode="hardware", B=[[.2, .4]], R=np.eye(2)))
    with pytest.raises(ValueError, match="Reference columns"):
        engine.run_lqr_control(dict(cfg, x_ref=[1., 2.]))
    run = engine.run_lqr_control(cfg)
    for count in [0, len(run["time"])+1]:
        with pytest.raises(ValueError, match="sample count"):
            engine.lqr_export(dict(shown=count))


def test_ddc_cannot_export_unobserved_samples(engine):
    result = engine.run_ddc_ncbt(dict(ts=.05))
    n = len(result["collect"]["time"])
    with pytest.raises(ValueError, match="sample count"):
        engine.ddc_export(dict(collection=n+1, control=0))
    with pytest.raises(ValueError, match="complete collection"):
        engine.ddc_export(dict(collection=n-1, control=1))


def test_preview_uses_the_generated_prbs_register_and_actual_session_length(engine):
    cfg = dict(waveform="prbs", duration=.5, ts=.05, prbs_bits=8, var_tb=2)
    with pytest.warns(UserWarning, match="using 9"):
        preview = engine.preview_excitation(cfg)
    # There are no 8-bit taps in the desktop table. The next supported size is 9.
    assert preview["prbs_seq_samples"] == 511 * 2
    assert preview["n_samples"] == 10
    assert preview["prbs_periods"] == pytest.approx(10 / 1022)
    assert engine.preview_excitation(dict(ts=.05, duration=1))["prbs_seq_samples"] == 31 * 3
    for period, duration in [(0, 1), (.1, 0), (.001, 1001)]:
        with pytest.raises(ValueError, match="samples"):
            engine.preview_excitation(dict(cfg, ts=period, duration=duration))

def test_validation_panel_uses_desktop_metrics_and_equations_on_the_same_record(engine, monkeypatch, tmp_path):
    from pydaq import system_identification as desktop

    cfg = dict(ts=.05, session_duration=10, excitation="prbs", degree=1, out_lag=2, inp_lag=2)
    result = engine.run_get_model(cfg)
    record, _ = engine._comparison_source
    experiment = engine._model(cfg, .05)
    expected = {}
    monkeypatch.setattr(desktop, "plot_combined_results_with_metrics", lambda **kwargs: expected.update(kwargs))
    experiment._show_identification(record, experiment._fit_record(record))
    panel = expected["model_panel"]

    from PySide6 import QtWidgets as W
    from pydaq.guis.realtime_plot import _export_model_report

    qt_metrics = W.QTableWidget(len(expected["metrics_namelist"]), 2)
    for row, cells in enumerate(zip(expected["metrics_namelist"], expected["metrics_vallist"])):
        for col, cell in enumerate(cells):
            qt_metrics.setItem(row, col, W.QTableWidgetItem(cell))
    path = tmp_path / "model_report.md"
    monkeypatch.setattr(W.QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
    _export_model_report(None, qt_metrics, panel)
    assert path.read_bytes() == result["report_md"].encode()
    assert result["metric_rows"] == list(map(list, zip(expected["metrics_namelist"], expected["metrics_vallist"])))
    assert result["validation"] == panel["validation"]
    assert result["err_rows"] == panel["err_rows"]
    assert result["equation_texts"] == panel["equation_texts"]
    assert result["transfer_sections"] == panel["transfers"]
    np.testing.assert_allclose(result["yhat_valid"], expected["yhat"].ravel())
    np.testing.assert_allclose(result["autocorr"]["values"], expected["residuals"][0])
    np.testing.assert_allclose(result["crosscorr"]["values"], expected["cross_corr"][0])


def test_offline_uses_desktop_candidate_budget_and_complete_excitation_blocks(engine, qtbot, monkeypatch):
    from pydaq.guis.offline_identification import OfflineIdentificationWindow
    from pydaq.system_identification import SystemIdentification
    from pydaq.utils import offline_identification as offline
    from pydaq.utils.identification import IdentificationRecord

    n, block = 200, 63
    u = np.random.default_rng(45).uniform(0, 5, n)
    y = np.convolve(u, .2 * .8 ** np.arange(32))[:n]
    data = dict(ts=.05, time=(np.arange(n)*.05).tolist(), u=u.tolist(), y=y.tolist(),
                excitation_metadata={"block_samples": block})
    record = IdentificationRecord(data["u"], data["y"], data["time"], 0, 0, n, (.05, "s"), None, block)
    desktop = OfflineIdentificationWindow(SystemIdentification(), record, {}, previously_seen=True)
    qtbot.addWidget(desktop)
    desktop.budget.setValue(4)
    expected, _, partition = desktop._configuration()
    args = dict(recording=data, budget=4, inp_lag_max=3, out_lag_max=3, degree_max=2)
    preview = engine.preview_offline_search(args)
    assert preview["text"] == desktop.preview.text()
    assert preview["counts"] == [63, 63, 63]
    with pytest.raises(ValueError, match="complete excitation blocks"):
        engine.preview_offline_search(dict(args, recording={**data, "excitation_metadata":{"block_samples":100}}))
    selected = []
    actual = offline.search_offline

    def capture(record, part, candidates, *args, **kwargs):
        selected.extend(candidates)
        assert part == partition
        return actual(record, part, candidates, *args, **kwargs)

    monkeypatch.setattr(offline, "search_offline", capture)
    engine.run_offline_search(dict(recording=data, budget=4, inp_lag_max=3, out_lag_max=3, degree_max=2))
    for candidate, reference in zip(selected, expected, strict=True):
        assert all(candidate[key] == reference[key] for key in ("selection_method", "basis", "degree", "inp_lag", "out_lag"))


@pytest.mark.parametrize("duration, count", [(3., 61), (.15, 4), (.129, 3)])
def test_acquisition_keeps_the_last_desktop_scan(engine, duration, count):
    from pydaq.utils.timing import sample_count

    result = engine.run_get_data(dict(ts=.05, session_duration=duration, channels=["A0"]))
    assert sample_count(duration, .05) == count
    np.testing.assert_allclose(result["time"], np.arange(count)*.05)
    assert len(result["channels"]["A0"]) == count
    assert len(result["artifacts"]["data.dat"].splitlines()) == count


def test_arduino_step_pairs_follow_the_first_applied_hold(engine):
    from virtual_lab.sim_web.boards import VirtualArduinoBoard
    from virtual_lab.sim_web.plants import create_plant

    ts = .05
    result = engine.run_step_response(dict(ts=ts, session_duration=4., step_time=1., u_init=0., u_final=5.,
                                           input_channel="A0", output_channel="D3"))
    times = np.arange(1, 81) * ts
    np.testing.assert_allclose(result["time"], times)
    np.testing.assert_allclose(result["input"], np.where(np.arange(80)*ts >= 1., 5., 0.))
    plant, board, rng = create_plant("rc_two_stage"), VirtualArduinoBoard(), np.random.default_rng(2026)
    expected = [board.step_plant(plant, value, ts, channels=["A0"], output_channel="D3", rng=rng)["ai"][0]
                for value in result["input"]]
    np.testing.assert_allclose(result["output"], expected)


def test_ncbt_custom_excitation_preserves_complete_blocks_preview_and_run(engine):
    from pydaq.utils.excitation import prepare_excitation
    params = dict(hold=.03, low=.31, middle=1.45, high=2.71, seed=38)
    cfg = dict(ts=.01, mode="simulation", excitation_source="ternary", source_params=params,
               u_min=0, u_max=3., collect_duration=4.33, control_duration=.3,
               plant_num=[0., .2], plant_den=[1., -.8])
    reference = prepare_excitation("ternary", .01, 4.33, params, (0., 3.))
    preview = engine.preview_signal_source(dict(kind="ternary", ts=.01, duration=4.33, params=params,
                                                cycle_mode="simulation", bounds=[0., 3.]))
    np.testing.assert_array_equal(preview["applied"], reference.values)
    result = engine.run_ddc_ncbt(cfg)
    np.testing.assert_array_equal(result["collect"]["u"], reference.values)
    meta = json.loads(result["artifacts"]["timing.json"])["excitation"]
    assert meta["parameters"] == params
    assert meta["block_samples"] == reference.block_samples
    with pytest.raises(ValueError, match="output limits"):
        engine.run_ddc_ncbt(dict(cfg, u_max=2.6))


def test_continuous_live_identification_repeats_the_complete_native_block_until_stopped(engine):
    from pydaq.utils.excitation import prepare_excitation
    from pydaq.utils.live_identification import LiveExcitation
    ts = .05
    cfg = dict(ts=ts, session_duration=1., continuous=True, start_at=.15,
               excitation="prbs", prbs_bits=4, var_tb=2, seed=1, ao_min=.31, ao_max=3.88)
    params = dict(bits=4, samples_per_bit=2, seed=1, low=.31, high=3.88)
    block = prepare_excitation("prbs", ts, 30*ts, params, (0.,5.), pwm="floor")
    native = LiveExcitation(block.values, ts, block.block_samples, arduino=True)
    engine.live_start(cfg)
    for _ in range(25):
        snapshot = engine.live_next({"chunk":5, "update_every":500})
        assert not snapshot["done"]
    record = snapshot["recording"]
    assert len(record["time"]) == 125
    np.testing.assert_allclose(record["time"], (3+np.arange(125))*ts)
    np.testing.assert_array_equal(record["requested"], [native[i] for i in range(3,128)])
    np.testing.assert_allclose(record["u"], native.duty[np.arange(3,128)%len(native.values)] * 5/255)
