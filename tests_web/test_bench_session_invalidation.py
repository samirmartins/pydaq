"""Changing the physical bench must not resume a session bound to a previous route."""
from copy import deepcopy

import numpy as np
import pytest
from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("change",["plant","board","reset"])
@pytest.mark.parametrize("route",["live","pid","ncbt"])
def test_bench_change_rejects_stale_virtual_commands(change,route):
    engine=WebSessionEngine()
    if route=="live":
        head=engine.live_start(dict(ts=.05,continuous=True,clocked=True,paired_arduino=True))
        advance=lambda:engine.live_next(dict(session=head["session"],chunk=2))
    elif route=="pid":
        engine.pid_live_start(dict(ts=.05))
        advance=lambda:engine.pid_live_step(dict(steps=2))
    else:
        head=engine.ddc_start(dict(ts=.05,clocked=True,prbs_bits=5,collect_duration=6))
        advance=lambda:engine.ddc_next(dict(session=head["session"],count=2))
    advance()
    if change=="plant":
        engine.select_plant("dc_motor")
    elif change=="board":
        engine.select_board("nidaq")
    else:
        engine.reset_plant()
    physical=engine.plant.state.copy();rng=deepcopy(engine.rng.bit_generator.state)
    with pytest.raises((ValueError,RuntimeError),match="live session|PID session|NCbT experiment"):
        advance()
    np.testing.assert_array_equal(engine.plant.state,physical)
    assert engine.rng.bit_generator.state==rng


def test_reset_keeps_committed_files_but_invalidates_the_previous_step():
    engine=WebSessionEngine()
    step=engine.run_step_response(dict(ts=.05,session_duration=4,calculate_pid=False))
    assert engine.last_step is step
    previous=dict(engine.artifacts)
    engine.reset_plant()
    assert engine.last_step is None and engine.last_static_sweep is None
    assert engine.artifacts==previous
    with pytest.raises(ValueError,match="Step Response"):
        engine.design_auto_prbs({"use_last_step":True})


@pytest.mark.timeout(120)
def test_reset_prevents_reusing_the_last_step_but_keeps_its_files(shared_simulator_bundle):
    import os
    import subprocess
    from pathlib import Path
    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN,str(Path(__file__).parent/"e2e"/"bench_reset_invalidation.cjs"),server.base_url],
                       check=True,timeout=105,env=dict(os.environ,NODE_PATH=NODE_MODULES))
