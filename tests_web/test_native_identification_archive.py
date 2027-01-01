"""Save=Yes keeps the released fixed-identification file contract separate from preview data."""
from io import StringIO
import json

import numpy as np
import pytest
from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("board",["arduino","nidaq"])
@pytest.mark.parametrize("kind",["prbs","aprbs"])
def test_fixed_native_archive_preserves_all_untrimmed_scans_and_command_times(board,kind):
    engine=WebSessionEngine(board_family=board)
    cfg=dict(ts=.05,session_duration=4.,start_at=.5,paired_arduino=True,clocked=True,native_archive=True,
             excitation=kind,prbs_bits=5,var_tb=1,seed=37)
    header=engine.prepare_offline_recording(cfg)
    frame=engine.recording_next(dict(session=header["session"],count=header["total"]))
    result=frame["result"]
    files=frame["archive"]
    expected={"input_time.dat","time.dat","input.dat","output.dat","timing.json"}
    assert set(files)==expected|({"excitation.dat"} if kind=="aprbs" else set())
    timing=json.loads(files["timing.json"])
    assert timing["samples"]==80 and timing["valid"] and timing["complete"]
    rows={key:np.loadtxt(StringIO(files[key+".dat"])) for key in ["time","input_time","input","output"]}
    for key,raw in [("time","time"),("input","u"),("output","y")]:
        np.testing.assert_array_equal(rows[key],frame[raw])
    before=1 if board=="arduino" else 0
    np.testing.assert_allclose(rows["time"],(np.arange(80)+before)*.05,atol=1e-14,rtol=0)
    np.testing.assert_allclose(rows["input_time"],np.arange(80)*.05,atol=1e-14,rtol=0)
    assert result["offset"]==10 and len(result["time"])==70-before
    if kind=="aprbs":
        combined=np.loadtxt(StringIO(files["excitation.dat"]))
        assert combined.shape==(80,4)
        np.testing.assert_array_equal(combined[:,[0,2,3]],np.column_stack([rows[k] for k in ("time","input","output")]))


def test_automatic_recording_uses_the_confirmed_prbs_recipe_not_a_fresh_design():
    engine=WebSessionEngine()
    recipe=dict(bits=5,hold=1,periods=2,tau_s=.42,settling_s=1.43,delay_s=.017,source="Imported Step Response")
    cfg=dict(ts=.05,session_duration=3.2,paired_arduino=True,clocked=True,native_archive=True,
             excitation="prbs",prbs_bits=5,var_tb=1,seed=37,ao_min=0.,ao_max=5.,confirmed_ident_prbs=recipe)
    head=engine.prepare_offline_recording(cfg)
    archive=engine.recording_next(dict(session=head["session"],count=64))["archive"]
    meta=json.loads(archive["timing.json"])["prbs_design"]
    assert meta["register_bits"]==5 and meta["period_samples"]==31
    assert meta["recorded_samples"]==64 and meta["requested_seed"]==37 and meta["effective_seed"]==6
    assert meta["periods"]==2 and meta["analysis_samples"]==62
    assert meta["step"]=={"source":"Imported Step Response","tau_s":.42,"settling_time_s":1.43,"delay_s":.017}


@pytest.mark.parametrize("board",["arduino","nidaq"])
def test_manual_results_export_keeps_the_same_raw_scans_as_automatic_save(board):
    engine=WebSessionEngine(board_family=board)
    cfg=dict(ts=.05,session_duration=4.,start_at=.5,paired_arduino=True,clocked=True,native_archive=True,
             excitation="prbs",prbs_bits=5,var_tb=1,seed=37)
    header=engine.prepare_offline_recording(cfg)
    frame=engine.recording_next(dict(session=header["session"],count=header["total"]))
    uninterrupted=WebSessionEngine(board_family=board).prepare_offline_recording(
        dict(cfg,clocked=False,native_archive=False,include_raw_clock=True))
    assert uninterrupted==frame["result"]
    fitted=engine.run_get_model(dict(cfg,recording=frame["result"]))
    exported=engine.model_export(dict(recording=fitted["recording"]))
    assert fitted["recording"]["offset"]==10
    assert len(fitted["recording"]["time"])==70-(board=="arduino")
    assert json.loads(exported["timing.json"])["samples"]==80
    for name in ("time","input_time","input","output"):
        np.testing.assert_array_equal(np.loadtxt(StringIO(exported[name+".dat"])),
                                      np.loadtxt(StringIO(frame["archive"][name+".dat"])))


@pytest.mark.parametrize("live", [False, True])
def test_measured_prbs_probe_keeps_its_own_clock_and_native_filenames(live):
    engine = WebSessionEngine()
    probe = dict(time=[.01, .02, .03], input=[0., 5., 5.], output=[0., .2, .45])
    recipe = dict(bits=5, hold=1, periods=2, tau_s=.42, settling_s=1.43, delay_s=.017,
                  source="Virtual Plant Step Probe", probe=probe)
    cfg = dict(ts=.05, session_duration=3.2, clocked=True, native_archive=True, excitation="prbs",
               prbs_bits=5, var_tb=1, ao_min=0., ao_max=5., confirmed_ident_prbs=recipe)
    if live:
        token = engine.live_start(dict(cfg, continuous=True, update_every=1000))["session"]
        engine.live_next(dict(session=token, chunk=64))
        archives = [engine.live_stop(dict(session=token, save=True))["artifacts"]]
    else:
        token = engine.prepare_offline_recording(cfg)["session"]
        frame = engine.recording_next(dict(session=token, count=64))
        archives = [frame["archive"], engine.model_export(dict(recording=frame["result"]))]
    for files in archives:
        for name, values in probe.items():
            np.testing.assert_array_equal(np.loadtxt(StringIO(files[f"prbs_step_{name}.dat"])), values)
        assert json.loads(files["timing.json"])["prbs_step"]["samples"] == 3
