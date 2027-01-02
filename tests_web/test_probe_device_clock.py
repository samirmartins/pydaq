"""The automatic dynamics probe may never acquire beyond its external device deadline."""
from copy import deepcopy

import numpy as np
import pytest
from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("board",["arduino","nidaq"])
def test_real_time_probe_starts_without_sampling_and_computes_the_identical_dynamics(board):
    cfg=dict(ts=.025,ao_min=0.,ao_max=5.,probe_duration=8.,input_channel="A0" if board=="arduino" else "ai0")
    ref=WebSessionEngine(board_family=board)
    direct=ref.design_auto_prbs(cfg)
    engine=WebSessionEngine(board_family=board)
    rng=deepcopy(engine.rng.bit_generator.state)
    frame=engine.prbs_probe_start(dict(cfg,clocked=True))
    token=frame["session"]
    assert frame["stage"]=="clock" and frame["time"]==[]
    assert engine.rng.bit_generator.state==rng
    assert frame["period"]==(.01 if board=="arduino" else .025)
    progress=engine.prbs_probe_next(dict(session=token,count=3))
    assert len(progress["time"])==3
    stages=[]
    for _ in range(240):
        frame=engine.prbs_probe_next(dict(session=token,count=5))
        stages.append(frame.get("stage"))
        if "plan" in frame:break
    for key in ("prbs_bits","var_tb","tau_s","settling_s","delay_s","periods","step_probe"):
        assert frame["plan"][key]==direct[key]
    assert stages.index("estimate")<stages.index("design")
    np.testing.assert_array_equal(engine.plant.state,ref.plant.state)
    assert engine.rng.bit_generator.state==ref.rng.bit_generator.state


def test_no_active_probe_after_cancel_or_board_change():
    engine=WebSessionEngine()
    cfg=dict(ts=.025,ao_min=0.,ao_max=5.,clocked=True)
    head=engine.prbs_probe_start(cfg)
    engine.prbs_probe_next(dict(session=head["session"],count=4))
    rng=deepcopy(engine.rng.bit_generator.state);state=engine.plant.state.copy()
    engine.prbs_probe_cancel(head)
    with pytest.raises(ValueError,match="active step probe"):
        engine.prbs_probe_next(head)
    assert engine.rng.bit_generator.state==rng
    np.testing.assert_array_equal(engine.plant.state,state)
    head=engine.prbs_probe_start(cfg)
    engine.select_board("nidaq")
    with pytest.raises(ValueError,match="active step probe"):
        engine.prbs_probe_next(head)


@pytest.mark.parametrize("board",["arduino","nidaq"])
def test_clocked_calibration_returns_settling_without_requiring_prbs_options(board):
    cfg=dict(ts=.025,ao_min=0.,ao_max=5.,probe_duration=8.,clocked=True,calibration_only=True)
    expected_engine=WebSessionEngine(board_family=board)
    expected=expected_engine._probe_step(cfg,.025,0.,5.)[-1]
    actual=WebSessionEngine(board_family=board)
    frame=actual.prbs_probe_start(cfg)
    token=frame["session"]
    for _ in range(100):
        frame=actual.prbs_probe_next(dict(session=token,count=12))
        if "plan" in frame:break
    assert frame["plan"]=={"settling_s":expected.settling_time}
