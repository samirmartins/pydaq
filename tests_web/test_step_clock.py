"""A finite open-loop interval ends at a measured input/output pair, not a future hold."""
from copy import deepcopy
import json
import numpy as np
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("board,inputs,outputs", [
    ("arduino", ["A1","A0"], ["D9","D10"]), ("nidaq", ["ai1","ai0"], ["ao1","ao0"])])
@pytest.mark.parametrize("ts", [.004,.02,.05,.1])
def test_step_clock_preserves_board_timing_all_channels_and_artifacts(board,inputs,outputs,ts):
    cfg=dict(ts=ts,session_duration=4.013,input_channels=inputs,output_channels=outputs,
             u_init=0.,u_final=4.,step_time=.5,calculate_pid=False)
    baseline=WebSessionEngine(board_family=board)
    ref=baseline.run_step_response(cfg)
    engine=WebSessionEngine(board_family=board)
    rng=deepcopy(engine.rng.bit_generator.state)
    header=engine.output_start(dict(cfg,kind="open_loop"))
    first,count=ref["time"][0],len(ref["time"])
    assert header["first"]==first and header["total"]==count
    assert engine.rng.bit_generator.state==rng and engine.last_step is None
    actual=[];elapsed=0
    for n in [1,2,14,count]:
        frame=engine.output_next(dict(session=header["session"],count=n))
        actual.extend(frame["time"])
        for name in inputs:
            assert frame["measured"][name]==ref["measured_channels"][name][elapsed:frame["acquired"]]
            assert frame["time_channels"][name]==ref["time_channels"][name][elapsed:frame["acquired"]]
        elapsed=frame["acquired"]
        if not frame["done"]: assert engine.last_step is None and "result" not in frame
    assert actual==ref["time"]
    assert frame["result"]==dict(ref,states=baseline.scan_states)
    assert engine.rng.bit_generator.state==baseline.rng.bit_generator.state


@pytest.mark.parametrize("board",["arduino","nidaq"])
def test_stopping_an_open_loop_preserves_only_confirmed_pairs_and_never_estimates_from_its_future(board):
    engine=WebSessionEngine(board_family=board)
    cfg=dict(ts=.05,session_duration=4.,u_init=0.,u_final=4.,step_time=1.,calculate_pid=True)
    head=engine.output_start(dict(cfg,kind="open_loop"))
    assert head["total"]==80+(board=="nidaq")
    frame=engine.output_next(dict(session=head["session"],count=5))
    state=engine.plant.state.copy();rng=deepcopy(engine.rng.bit_generator.state)
    stopped=engine.output_stop(head)
    assert stopped["time"]==frame["time"] and len(stopped["artifacts"]["output.dat"].splitlines())==5
    receipt = json.loads(stopped["artifacts"]["timing.json"])
    assert receipt["complete"] is False and receipt["valid"] is False
    assert receipt["source"] == "simulation"
    assert stopped["zn"] is None and engine.last_step is None
    np.testing.assert_array_equal(engine.plant.state,state)
    assert engine.rng.bit_generator.state==rng


@pytest.mark.parametrize("board,pin,out", [("arduino", "A0", "D3"), ("nidaq", "ai0", "ao0")])
def test_siso_open_loop_time_archive_matches_the_released_writer(board, pin, out, tmp_path):
    from types import SimpleNamespace
    from pydaq.utils.base import Base

    engine = WebSessionEngine(board_family=board)
    result = engine.run_step_response({
        "ts": .05, "session_duration": .35, "step_time": .15, "u_init": 0., "u_final": 4.,
        "input_channels": [pin], "output_channels": [out], "calculate_pid": False,
    })
    Base._save_data(SimpleNamespace(path=tmp_path), result["time_channels"], "time.dat", raise_on_error=True)
    assert result["artifacts"]["time.dat"] == (tmp_path / "time.dat").read_text(encoding="utf-8")
    receipt = json.loads(result["artifacts"]["timing.json"])
    assert receipt["complete"] and receipt["valid"] and receipt["regular"]
    assert receipt["source"] == "simulation" and receipt["requested_s"] == .05


@pytest.mark.timeout(120)
def test_open_loop_workbench_stops_at_the_last_confirmed_pair_in_all_plot_modes(shared_simulator_bundle):
    import os
    import subprocess
    from pathlib import Path
    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN,str(Path(__file__).parent/"e2e"/"step_clock.cjs"),server.base_url],
                       check=True,timeout=90,env=dict(os.environ,NODE_PATH=NODE_MODULES))


def _released_step_fixture():
    time = np.arange(161) * .05
    elapsed = np.maximum(time - 1.2, 0.0)
    rise = 2.5 * (1 - (1 + elapsed / .55) * np.exp(-elapsed / .55))
    return time, np.where(time < 1.0, 0.0, 4.0), rise


@pytest.mark.parametrize("controller", ["P", "PI", "PID"])
def test_recorded_step_tuning_keeps_the_released_controller_table(controller):
    from pydaq.open_loop_experiment import OpenLoopExperiment

    time, command, rise = _released_step_fixture()
    measured = .25 + rise
    reference = OpenLoopExperiment(save=False)
    kp, ki, kd, tangent = reference.get_parameters(time, measured, 1., controller, 0., 4., "A0")
    actual = WebSessionEngine().tune_recorded_step(dict(
        time=time, input=command, output=measured, step_time_s=1., controller_type=controller,
    ))
    assert kp > 0
    np.testing.assert_allclose([actual["Kp"], actual["Ki"], actual["Kd"]], [kp, ki, kd], rtol=1e-14)
    np.testing.assert_allclose(actual["tangent_y"], np.interp(actual["tangent_t"], time, tangent), atol=1e-12)
    assert actual["L"] > 0 and actual["tau"] > 0


@pytest.mark.parametrize("case,warning", [
    ("descending", "no positive step response"),
    ("negative_gain", "no positive step response"),
    ("saturated", "no positive step response"),
    ("missing_transition", "no input transition"),
    ("short", "at least three aligned samples"),
])
def test_recorded_step_tuning_never_gives_gains_for_invalid_or_unsuitable_data(case, warning):
    time, command, rise = _released_step_fixture()
    measured = .25 + rise
    if case == "descending":
        command = 4. - command
        measured = 3. - rise
    elif case == "negative_gain":
        measured = 3. - rise
    elif case == "saturated":
        measured = np.full_like(time, 5.)
    elif case == "missing_transition":
        command = np.full_like(time, 4.)
    else:
        time, command, measured = time[:2], command[:2], measured[:2]
    actual = WebSessionEngine().tune_recorded_step(dict(
        time=time, input=command, output=measured, step_time_s=1., controller_type="PID",
    ))
    assert [actual["Kp"], actual["Ki"], actual["Kd"]] == [0., 0., 0.]
    assert any(warning in message for message in actual["warnings"])
