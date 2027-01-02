"""Check confirmed automatic PRBS metadata and usable periods in live archives."""
import json

import pytest
from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("board",["arduino","nidaq"])
def test_live_auto_prbs_archive_preserves_confirmed_design_and_complete_periods(board):
    engine=WebSessionEngine(board_family=board)
    cfg=dict(ts=.05,continuous=True,clocked=True,paired_arduino=True,start_at=.5,excitation="prbs",
             prbs_bits=5,seed=37,var_tb=1,ao_min=0.,ao_max=5.,update_every=1000,
             confirmed_ident_prbs=dict(bits=5,hold=1,periods=2,tau_s=.42,settling_s=1.43,delay_s=.017,source="Imported Step Response"))
    head=engine.live_start(cfg);token=head["session"]
    engine.live_next(dict(session=token,chunk=150+int(board=="arduino")))
    archive=engine.live_stop(dict(session=token,save=True))["artifacts"]
    assert set(archive)=={"time.dat","input.dat","output.dat","timing.json"}
    metadata=json.loads(archive["timing.json"])["prbs_design"]
    assert metadata["acquisition"]=="live" and metadata["recorded_samples"]==150
    assert metadata["analysis_samples"]==93 and metadata["complete_periods"]==3
    assert metadata["prefix_samples"]==(30 if board=="arduino" else 31)
    assert metadata["trailing_samples"]==(27 if board=="arduino" else 26)
    assert metadata["expected_samples"] is None
    assert metadata["requested_seed"]==37 and metadata["effective_seed"]==6
    assert metadata["step"]=={"source":"Imported Step Response","tau_s":.42,"settling_time_s":1.43,"delay_s":.017}
