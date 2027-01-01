"""Stopping fixed identification retains the confirmed raw file, not an incomplete fit."""
import io
import json

import numpy as np
import pytest
from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("board",["arduino","nidaq"])
def test_fixed_stop_can_archive_raw_data_before_the_delayed_fit_begins(board):
    engine=WebSessionEngine(board_family=board)
    cfg=dict(ts=.05,session_duration=4.,start_at=.5,paired_arduino=True,clocked=True,
             excitation="prbs",prbs_bits=5,var_tb=1,seed=37)
    token=engine.prepare_offline_recording(cfg)["session"]
    a=engine.recording_next(dict(session=token,count=3))
    b=engine.recording_next(dict(session=token,count=4))
    end=engine.recording_stop(dict(session=token,archive_partial=True))
    assert end["acquired"]==7 and not engine.model_history
    files=end["artifacts"]
    timing=json.loads(files["timing.json"])
    writes=np.loadtxt(io.StringIO(files["input_time.dat"]))
    np.testing.assert_allclose(writes,np.arange(7)*.05)
    np.testing.assert_array_equal(writes,a["write_time"]+b["write_time"])
    if board=="arduino":
        np.testing.assert_allclose(np.loadtxt(io.StringIO(files["time.dat"])),writes+.05)
    assert not timing["valid"] and not timing["complete"]
    assert timing["samples"]==7 and timing["expected_samples"]==80
    assert timing["excitation"]["recorded_samples"]==7 and timing["excitation"]["planned_samples"]==80
    for key,name in [("time","time.dat"),("u","input.dat"),("y","output.dat")]:
        np.testing.assert_allclose(np.loadtxt(io.StringIO(files[name])),a[key]+b[key])
    with pytest.raises(ValueError,match="active recording"):
        engine.recording_next(dict(session=token,count=1))


def test_empty_fixed_recording_creates_no_archive():
    engine=WebSessionEngine()
    token=engine.prepare_offline_recording(dict(ts=.05,session_duration=4.,clocked=True))["session"]
    assert engine.recording_stop(dict(session=token,archive_partial=True))=={"acquired":0}


@pytest.mark.timeout(135)
def test_save_yes_downloads_the_stopped_prefix_but_does_not_start_identification(shared_simulator_bundle):
    import os
    import subprocess
    from pathlib import Path
    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN,str(Path(__file__).parent/"e2e"/"partial_identification_save.cjs"),server.base_url],
                       check=True,timeout=115,env=dict(os.environ,NODE_PATH=NODE_MODULES))


@pytest.mark.parametrize("board",["arduino","nidaq"])
def test_fixed_identification_device_loss_cannot_resume_or_change_the_exported_prefix(board):
    engine=WebSessionEngine(board_family=board)
    cfg=dict(ts=.05,session_duration=4.,clocked=True,paired_arduino=True,excitation="prbs",seed=37)
    token=engine.prepare_offline_recording(cfg)["session"]
    confirmed=engine.recording_next(dict(session=token,count=7))
    engine.set_board_fault("disconnected")
    with pytest.raises(ConnectionError,match="disconnected"):
        engine.recording_next(dict(session=token,count=3))
    engine.set_board_fault(None)
    with pytest.raises(RuntimeError,match="disconnected"):
        engine.recording_next(dict(session=token,count=3))
    final=engine.recording_stop(dict(session=token,archive_partial=True))
    timing=json.loads(final["artifacts"]["timing.json"])
    assert final["acquired"]==7 and not timing["valid"] and not timing["complete"]
    assert "disconnected" in timing["error"] and not engine.model_history
    np.testing.assert_array_equal(np.loadtxt(io.StringIO(final["artifacts"]["time.dat"])),confirmed["time"])
    assert engine.prepare_offline_recording(cfg)["session"]!=token
