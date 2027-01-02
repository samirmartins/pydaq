"""Collection and controller windows expose independent clocks and confirmed samples."""
from copy import deepcopy
import json

import numpy as np
import pytest
from virtual_lab.sim_web.engine import WebSessionEngine


def config(mode):
    return dict(mode=mode,ts=.01,collect_duration=4.33,control_duration=2.,excitation_source="prbs",
                prbs_bits=7,seed=83,num_m=[0.,.25],den_m=[1.,-.75],l=20,setpoint=2.5,
                plant_num=[0.,.2],plant_den=[1.,-.8])


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_last_step_matches_the_ncbt_scan_clock_without_changing_the_recording(board):
    engine = WebSessionEngine(board_family=board)
    engine.board.noise_scale = 0
    pin, drive = ("A1", "D3") if board == "arduino" else ("ai1", "ao0")
    cfg = dict(ts=.05, input_channel=pin, output_channel=drive, mode="hardware")
    step = engine.run_step_response(dict(cfg, session_duration=10., step_time=2., u_init=0.,
                                         u_final=5., calculate_pid=False))
    original = deepcopy(step)
    # Independently collect the same step using the NCbT read-before-write loop.
    scan, _ = engine._sample_target(cfg, cfg["ts"])
    direct = np.array([scan(value) for value in step["input"]])
    t = np.arange(len(direct)) * cfg["ts"]
    # Arduino's first ADC read has no preceding command and its final read
    # has no following command. Compare only the common measured interval.
    start = int(board == "arduino")
    expected = dict(time=t[start:], u=direct[start:, 0], y=direct[start:, 1])
    replay = engine.run_ddc_ncbt(dict(cfg, excitation_source="last_step"))
    for key, values in expected.items():
        np.testing.assert_allclose(replay["collect"][key], values, atol=1e-13)
    reference = engine.run_ddc_ncbt(dict(cfg, excitation_source="recorded", **expected))
    np.testing.assert_allclose(replay["rho"], reference["rho"], rtol=1e-10)
    assert engine.last_step == original


@pytest.mark.parametrize("board",["arduino","nidaq"])
@pytest.mark.parametrize("mode",["hardware","simulation"])
def test_clocked_ncbt_uses_the_native_collection_control_and_released_numerics(board,mode):
    cfg=config(mode)
    ref=WebSessionEngine(board_family=board).run_ddc_ncbt(cfg)
    engine=WebSessionEngine(board_family=board)
    rng=deepcopy(engine.rng.bit_generator.state)
    header=engine.ddc_start(dict(cfg,clocked=True))
    token=header["session"]
    assert header["phase"]=="collection_ready" and header["total"]==434
    assert "collect" not in header and engine.rng.bit_generator.state==rng
    previous=0
    while True:
        frame=engine.ddc_next(dict(session=token,count=19))
        seen=len(frame["collect"]["time"])
        assert 0<=seen-previous<=19
        previous=seen
        if frame["phase"]=="estimate":break
        assert frame["phase"]=="collect"
    assert frame["collect"]==ref["collect"]
    transition=engine.ddc_next(dict(session=token,count=1))
    assert transition["phase"]=="control_ready" and transition["total"]==201
    assert transition["control"]["time"]==[]
    previous=0
    while True:
        result=engine.ddc_next(dict(session=token,count=11))
        seen=len(result["control"]["time"])
        assert 0<seen-previous<=11
        previous=seen
        if result["phase"]=="done":break
    for field in ("rho","tf_num","tf_den","control","collect","artifacts"):
        assert result[field]==ref[field]


def test_ncbt_stop_does_not_continue_writes_or_replay_the_old_success():
    engine=WebSessionEngine()
    head=engine.ddc_start(dict(config("hardware"),clocked=True))
    frame=engine.ddc_next(dict(session=head["session"],count=6))
    state=engine.plant.state.copy()
    engine.ddc_stop(head)
    files=engine.ddc_export(dict(collection=6,control=0))
    assert len(frame["collect"]["time"])==len(files["prbs.dat"].splitlines())-1==6
    assert not json.loads(files["timing.json"])["collection"]["complete"]
    np.testing.assert_array_equal(engine.plant.state,state)
    resumed=engine.ddc_start(dict(config("hardware"),clocked=True))
    with pytest.raises(ValueError,match="active NCbT"):
        engine.ddc_next(head)
    assert len(engine.ddc_next(dict(session=resumed["session"],count=1))["collect"]["time"])==1


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
def test_failed_ncbt_start_cannot_reopen_a_previous_session_as_current(board):
    engine = WebSessionEngine(board_family=board)
    setup = dict(config("hardware"), clocked=True)
    first = engine.ddc_start(setup)
    engine.ddc_next(dict(session=first["session"], count=6))
    stopped = engine.ddc_stop(dict(session=first["session"], include_frame=True))
    assert len(stopped["frame"]["collect"]["time"]) == 6
    assert "prbs.dat" in engine.ddc_export(dict(collection=6, control=0))

    with pytest.raises(ValueError, match="safe output"):
        engine.ddc_start(dict(setup, u_min=.25))
    assert engine.ddc_stop(dict(session=first["session"], include_frame=True)) == {"stopped": True}
    with pytest.raises(RuntimeError, match="No NCbT samples"):
        engine.ddc_export(dict(collection=6, control=0))

    reopened = engine.ddc_start(setup)
    assert reopened["session"] != first["session"]
    assert len(engine.ddc_next(dict(session=reopened["session"], count=1))["collect"]["time"]) == 1
    engine.ddc_stop(dict(session=reopened["session"]))
    assert engine.ddc_stop(dict(session=first["session"], include_frame=True)) == {"stopped": True}
    with pytest.raises(ValueError, match="No matching NCbT recording"):
        engine.ddc_export(dict(session=first["session"], collection=1, control=0))
    assert len(engine.ddc_export(dict(session=reopened["session"], collection=1, control=0))[
        "prbs.dat"].splitlines()) == 2


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("denominator", [[1., -1.], [1., -1.05], [1., 0., 1.]])
def test_ncbt_rejects_unstable_simulated_plants_before_collection(board, denominator):
    engine = WebSessionEngine(board_family=board)
    setup = dict(config("simulation"), clocked=True, plant_den=denominator)
    with pytest.raises(ValueError, match="simulated plant is unstable"):
        engine.ddc_start(setup)
    with pytest.raises(RuntimeError, match="No NCbT samples"):
        engine.ddc_export(dict(collection=1, control=0))


def test_ncbt_normalizes_scaled_plant_coefficients_and_keeps_a_pure_delay():
    engine = WebSessionEngine()
    base = config("simulation")
    reference = engine.run_ddc_ncbt(base)
    scaled = engine.run_ddc_ncbt(dict(base, plant_num=[0, 2e-10], plant_den=[1e-9, -8e-10]))
    np.testing.assert_allclose(scaled["rho"], reference["rho"], rtol=1e-12, atol=1e-12)
    np.testing.assert_allclose(scaled["control"]["measured"], reference["control"]["measured"], atol=1e-12)
    assert scaled["control"]["measured"][0] == 0.


@pytest.mark.parametrize("board", ["arduino", "nidaq"])
@pytest.mark.parametrize("phase", ["collection", "control"])
def test_ncbt_device_failure_marks_only_the_interrupted_recording_phase(board, phase):
    engine = WebSessionEngine(board_family=board)
    setup = dict(config("hardware"), clocked=True)
    head = engine.ddc_start(setup)
    token = head["session"]
    if phase == "control":
        while engine.ddc_next(dict(session=token, count=200))["phase"] != "estimate":
            pass
        assert engine.ddc_next(dict(session=token, count=1))["phase"] == "control_ready"
    observed = engine.ddc_next(dict(session=token, count=6))
    count = len(observed["collect"]["time"])
    controlled = len(observed.get("control", {}).get("time", []))
    confirmed = engine.plant.state.copy()
    engine.set_board_fault("disconnected")
    with pytest.raises(ConnectionError, match="disconnected"):
        engine.ddc_next(dict(session=token, count=40))
    with pytest.raises(ValueError, match="No active NCbT"):
        engine.ddc_next(dict(session=token, count=1))
    np.testing.assert_array_equal(engine.plant.state, confirmed)
    artifact = engine.ddc_export(dict(session=token, collection=count, control=controlled))
    receipt = json.loads(artifact["timing.json"])
    assert receipt["collection"]["samples"] == count
    assert receipt["control"]["samples"] == controlled
    assert receipt["collection"]["complete"] == (phase == "control")
    assert not receipt[phase]["complete"] and not receipt[phase]["valid"]
    assert "disconnected" in receipt[phase]["error"]
    assert "error" not in receipt["control" if phase == "collection" else "collection"]


@pytest.mark.parametrize("numerator,denominator,reason", [
    ([0.,0.],[1.,-.8],"nonzero numerator"),
    ([0.,.2],[0.,-.8],"nonzero leading denominator"),
    ([0.,np.nan],[1.,-.8],"finite coefficients"),
    ([0.,1e308],[1e-308,-8e-309],"non-finite normalized coefficients"),
])
def test_invalid_ncbt_transfer_function_cannot_open_a_recording(numerator,denominator,reason):
    engine=WebSessionEngine()
    cfg=dict(config("simulation"),clocked=True,plant_num=numerator,plant_den=denominator)
    with pytest.raises(ValueError,match=reason):
        engine.ddc_start(cfg)
    with pytest.raises(RuntimeError,match="No NCbT samples"):
        engine.ddc_export(dict(collection=1,control=0))
