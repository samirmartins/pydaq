"""LQR pauses, stops, and reports only elapsed controller cycles."""
from copy import deepcopy
import json

import numpy as np
import pytest
from virtual_lab.sim_web.engine import WebSessionEngine


def config(mode,ts):
    return dict(mode=mode, ts=ts, session_duration=.72, A=[[.82,.04],[0,.72]],B=[[.16],[.26]],
                C=[[1,0],[0,1]],D=[[0.],[0.]],Q=[[1,0],[0,1]],R=[[.3]],
                x_ref=[.4,.6],u_eq=[1.])


@pytest.mark.parametrize("board", ["arduino","nidaq"])
@pytest.mark.parametrize("mode", ["hardware","simulation"])
@pytest.mark.parametrize("ts", [.02,.05])
def test_lqr_incremental_cycles_match_full_reference(board,mode,ts):
    cfg=config(mode,ts)
    baseline=WebSessionEngine(board_family=board)
    ref=baseline.run_lqr_control(cfg)
    engine=WebSessionEngine(board_family=board)
    rng=deepcopy(engine.rng.bit_generator.state)
    head=engine.lqr_start(cfg)
    assert head["total"]==len(ref["time"]) and head["period"]==ts and head["first"]==0
    assert engine.rng.bit_generator.state==rng and "time" not in head
    count=0
    for batch in (1,4,100):
        frame=engine.lqr_next(dict(session=head["session"],count=batch))
        for key in ("time","x","outputs","state_error","inputs"):
            assert frame[key]==ref[key][count:frame["acquired"]]
        count=frame["acquired"]
        assert frame["done"]==("result" in frame)
    assert frame["result"]==ref
    np.testing.assert_array_equal(engine.plant.state,baseline.plant.state)
    assert engine.rng.bit_generator.state==baseline.rng.bit_generator.state


def test_stopped_lqr_cannot_export_unconfirmed_data_or_advance_stale_cycle():
    engine=WebSessionEngine()
    cfg=config("hardware",.02)
    head=engine.lqr_start(cfg)
    engine.lqr_next(dict(session=head["session"],count=5))
    state=engine.plant.state.copy()
    partial=engine.lqr_stop(head)
    assert len(partial["time"])==len(partial["artifacts"]["states.dat"].splitlines())==5
    timing=json.loads(partial["artifacts"]["timing.json"])
    assert timing["samples"]==5 and not timing["complete"]
    np.testing.assert_array_equal(engine.plant.state,state)
    with pytest.raises(ValueError,match="active LQR"):
        engine.lqr_next(dict(session=head["session"],count=1))
    head=engine.lqr_start(cfg)
    assert engine.lqr_stop(head) is None


@pytest.mark.timeout(120)
def test_lqr_workbench_stops_on_elapsed_simulation_or_device_cycles(shared_simulator_bundle):
    import os
    import subprocess
    from pathlib import Path
    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN,str(Path(__file__).parent/"e2e"/"lqr_device_clock.cjs"),server.base_url],
                       check=True,timeout=105,env=dict(os.environ,NODE_PATH=NODE_MODULES))


@pytest.mark.parametrize("reference,expected", [(20., 5.), (-20., 0.)])
def test_lqr_only_clamps_bipolar_ni_in_hardware_mode(reference, expected):
    engine = WebSessionEngine(board_family="nidaq")
    engine.select_board("nidaq", device="Dev2")
    setup = dict(config("hardware", .05), x_ref=[0., 0.], u_eq=[reference], session_duration=.15)
    recording = engine.run_lqr_control(setup)
    assert recording["u"] == [expected] * len(recording["time"])
    unconstrained = engine.run_lqr_control(dict(setup, mode="simulation", output_mode="free"))
    assert unconstrained["u"][0] == reference
