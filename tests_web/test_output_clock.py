"""Confirm the output actually written at each elapsed hold; do not publish future data."""
from copy import deepcopy
import json
import numpy as np
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("board,outputs", [("arduino",["D9","D10"]), ("nidaq",["ao0","ao1"])])
@pytest.mark.parametrize("ts", [.004,.02,.05,.1])
def test_clocked_outputs_equal_the_completed_reference_in_selected_channel_order(board,outputs,ts):
    cfg = dict(ts=ts, waveform=[[v,4-v] for v in [0,.5,1.5,2,3,4,2,1]],output_channels=outputs)
    ref = WebSessionEngine(board_family=board)
    expected = ref.run_send_data(cfg)
    engine = WebSessionEngine(board_family=board)
    before = deepcopy(engine.rng.bit_generator.state)
    header = engine.output_start(dict(cfg,kind="signal"))
    assert header["total"] == 8 and header["first"] == 0 and header["period"] == ts
    assert engine.rng.bit_generator.state == before and "time" not in header
    frames = [engine.output_next(dict(session=header["session"],count=n)) for n in (1,2,5)]
    for i,frame in enumerate(frames):
        assert frame["done"] == (i==2)
        assert "artifacts" not in frame
    actual = frames[-1]["result"]
    assert actual == dict(expected,states=ref.scan_states)
    assert [row for frame in frames for row in frame["time"]] == expected["time"]
    assert engine.rng.bit_generator.state == ref.rng.bit_generator.state


@pytest.mark.parametrize("board", ["arduino","nidaq"])
def test_stopped_signal_keeps_only_written_channels_and_honors_next_fault(board):
    engine=WebSessionEngine(board_family=board)
    cfg=dict(ts=.05,waveform=[1.,2.,3.,4.])
    token=engine.output_start(dict(cfg,kind="signal"))["session"]
    assert engine.output_next(dict(session=token,count=2))["acquired"] == 2
    rng=deepcopy(engine.rng.bit_generator.state);state=engine.plant.state.copy()
    engine.set_board_fault("disconnected")
    with pytest.raises(ConnectionError,match="disconnected"):
        engine.output_next(dict(session=token,count=1))
    result=engine.output_stop(dict(session=token))
    assert len(result["time"])==len(result["artifacts"]["input.dat"].splitlines())==2
    assert json.loads(result["artifacts"]["routing.json"])["ts"]==.05
    np.testing.assert_array_equal(engine.plant.state,state)
    assert engine.rng.bit_generator.state==rng
    with pytest.raises(ValueError,match="active output"):
        engine.output_next(dict(session=token,count=1))


def test_invalid_session_and_zero_samples_do_not_create_an_output_file():
    engine=WebSessionEngine()
    with pytest.raises(ValueError,match="period"):
        engine.output_start(dict(kind="signal",ts=0))
    header=engine.output_start(dict(kind="signal"))
    with pytest.raises(ValueError,match="positive"):
        engine.output_next(dict(session=header["session"],count=0))
    assert engine.output_stop(header) is None
    header=engine.output_start(dict(kind="signal"))
    engine.select_plant("rc_two_stage")
    with pytest.raises(ValueError,match="active output"):
        engine.output_stop(header)


@pytest.mark.timeout(120)
def test_signal_workbench_outputs_only_elapsed_samples_in_all_plot_modes(shared_simulator_bundle):
    import os
    import subprocess
    from pathlib import Path
    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN,str(Path(__file__).parent/"e2e"/"signal_clock.cjs"),server.base_url],
                       check=True,timeout=90,env=dict(os.environ,NODE_PATH=NODE_MODULES))
