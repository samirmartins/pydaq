"""A fresh identification recording advances and aligns real committed samples, not future data."""
from copy import deepcopy
import pytest
import numpy as np
from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("ts", [.02, .037])
def test_incremental_recording_matches_the_original_whole_record(board,ts):
    cfg=dict(ts=ts,session_duration=4.,start_at=.1,excitation="prbs",prbs_bits=5,var_tb=1,
             seed=81,paired_arduino=True,ao_min=0.,ao_max=5.)
    baseline=WebSessionEngine(board_family=board)
    direct=baseline.prepare_offline_recording(cfg)
    engine=WebSessionEngine(board_family=board)
    before=deepcopy(engine.rng.bit_generator.state)
    plan=engine.prepare_offline_recording(dict(cfg,clocked=True))
    assert engine.rng.bit_generator.state==before and "time" not in plan
    t=[];u=[];y=[]
    for count in (1,5,21,43,1000):
        frame=engine.recording_next(dict(session=plan["session"],count=count))
        t.extend(frame["time"]);u.extend(frame["u"]);y.extend(frame["y"])
        if frame["done"]:break
        assert "result" not in frame
    assert frame["result"]==direct
    if board=="arduino":
        assert (t,u,y)==(direct["raw"]["time"],direct["raw"]["u"],direct["raw"]["y"])
    np.testing.assert_array_equal(engine.plant.state,baseline.plant.state)
    assert engine.rng.bit_generator.state==baseline.rng.bit_generator.state


def test_stop_discards_unmeasured_tail_and_stale_session():
    engine=WebSessionEngine()
    args=dict(ts=.02,session_duration=4.,prbs_bits=5,seed=31,paired_arduino=True,clocked=True)
    token=engine.prepare_offline_recording(args)["session"]
    first=engine.recording_next(dict(session=token,count=8))
    physical=engine.plant.state.copy();rng=deepcopy(engine.rng.bit_generator.state)
    stopped=engine.recording_stop(dict(session=token))
    assert stopped=={"acquired":8} and not first["done"]
    np.testing.assert_array_equal(engine.plant.state,physical);assert engine.rng.bit_generator.state==rng
    with pytest.raises(ValueError,match="active recording"):
        engine.recording_next(dict(session=token,count=2))


def test_invalid_recording_requests_do_not_touch_the_plant_or_reuse_the_previous_board():
    engine=WebSessionEngine()
    with pytest.raises(ValueError,match="after start"):
        engine.prepare_offline_recording(dict(ts=.04,session_duration=4.,start_at=3.8,clocked=True))
    header=engine.prepare_offline_recording(dict(ts=.04,session_duration=4.,clocked=True))
    state=engine.plant.state.copy()
    with pytest.raises(ValueError,match="positive"):
        engine.recording_next(dict(session=header["session"],count=0))
    np.testing.assert_array_equal(engine.plant.state,state)
    engine.select_board("nidaq")
    with pytest.raises(ValueError,match="active recording"):
        engine.recording_stop(header)
