"""Live identification advances virtual hardware only when a device tick is due."""
from copy import deepcopy
import numpy as np
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_warmup_and_recorded_samples_advance_only_on_released_ticks(board):
    cfg=dict(ts=.05,session_duration=4,start_at=.10,continuous=True,paired_arduino=True,seed=81)
    baseline=WebSessionEngine(board_family=board)
    baseline.live_start(cfg)
    expected=baseline.live_next({"chunk":6})["recording"]
    engine=WebSessionEngine(board_family=board)
    initial=deepcopy(engine.rng.bit_generator.state)
    header=engine.live_start(dict(cfg,clocked=True))
    assert engine.rng.bit_generator.state==initial
    session=header["session"]
    prefix=2+int(board=="arduino")
    for i in range(prefix):
        frame=engine.live_next(dict(session=session,chunk=1))
        assert frame["ticks"]==1 and frame["warming"] and "recording" not in frame
    first=engine.live_next(dict(session=session,chunk=1))
    assert first["ticks"]==1 and len(first["recording"]["u"])==1
    full=engine.live_next(dict(session=session,chunk=5))
    assert full["recording"]==expected
    np.testing.assert_array_equal(engine.plant.state,baseline.plant.state)
    assert engine.rng.bit_generator.state==baseline.rng.bit_generator.state
    leaves=engine.plant.state.copy()
    engine.live_stop({"session":session})
    with pytest.raises(ValueError,match="live session"):
        engine.live_next(dict(session=session,chunk=1))
    np.testing.assert_array_equal(leaves,engine.plant.state)
