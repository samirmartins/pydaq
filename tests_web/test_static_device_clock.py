"""Static plateaus depend on confirmed ticks with no unpublished future sweep state."""
from copy import deepcopy

import numpy as np
import pytest
from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("board", ["arduino","nidaq"])
def test_sweep_starts_without_write_and_resumes_exactly_at_the_confirmed_point(board):
    args=dict(ts=.05,points=6,return_sweep=True,settle_s=.8)
    ref=WebSessionEngine(board_family=board)
    result=ref.run_static_sweep(args)
    engine=WebSessionEngine(board_family=board)
    rng=deepcopy(engine.rng.bit_generator.state)
    init=engine.static_start(dict(args,clocked=True))
    assert init["acquired"]==0 and init["first"]==(.05 if board=="arduino" else 0)
    assert init["period"]==.05 and not init["trace"]["time"]
    assert engine.rng.bit_generator.state==rng
    header=dict(session=init["session"])
    ticks=0
    for count in [1,3,8]+[47]*160:
        frame=engine.static_next(dict(header,count=count))
        observed=len(frame["trace"]["time"])
        assert 0<observed<=count
        ticks+=observed
        assert frame["acquired"]==ticks
        if frame["done"]:break
    assert frame["result"]==result
    assert engine.rng.bit_generator.state==ref.rng.bit_generator.state
    np.testing.assert_array_equal(engine.plant.state,ref.plant.state)


def test_restarting_or_cancelling_a_sweep_cannot_publish_stale_plateaus():
    engine=WebSessionEngine()
    cfg=dict(ts=.05,points=6,clocked=True)
    first=engine.static_start(cfg)
    engine.static_next(dict(session=first["session"],count=6))
    engine.static_cancel(first)
    second=engine.static_start(cfg)
    assert second["session"]!=first["session"]
    with pytest.raises(ValueError,match="active sweep"):
        engine.static_cancel(first)
    assert engine.last_static_sweep is None
    assert engine.static_next(dict(session=second["session"],count=1))["acquired"]==1


@pytest.mark.timeout(120)
def test_workbench_balances_static_sweep_worker_scans_with_actual_elapsed_time(shared_simulator_bundle):
    import os
    import subprocess
    from pathlib import Path
    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN,str(Path(__file__).parent/"e2e"/"static_device_clock.cjs"),server.base_url],
                       check=True,timeout=100,env=dict(os.environ,NODE_PATH=NODE_MODULES))
