import json

import pytest

from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("family,outputs,inputs", [
    ("arduino", ["D9 (PWM)", "D3 (PWM)"], ["A2", "A3", "A0"]),
    ("nidaq", ["Dev1/ao0", "Dev1/ao1"], ["Dev1/ai2", "Dev1/ai3", "Dev1/ai0"]),
])
def test_physical_wiring_is_independent_of_task_channels(family, outputs, inputs):
    engine = WebSessionEngine(board_family=family)
    board = engine.board
    board.noise_scale = 0
    board.wiring = dict(actuator=outputs[1].split()[0], primary=inputs[0], secondary=inputs[1])
    idle = board.step_plant(engine.plant, 5., .5, channels=inputs, output_channel=outputs[0])
    assert idle["ao"] == pytest.approx(5.)
    assert idle["ai"] == [board.quantize_ai(0.)] * 3
    active = board.step_plant(engine.plant, 5., .5, channels=inputs, output_channel=outputs[1])
    assert active["ai"][1] > active["ai"][0] > active["ai"][2]
    assert active["ai"][0] == board.quantize_ai(active["raw"]["ch0"])
    assert active["ai"][1] == board.quantize_ai(active["raw"]["ch1"])

    cfg = dict(kind="signal", ts=.05, waveform=[[0., 5.]] * 60, output_channels=outputs,
               input_channel=inputs[0], save_time=False)
    result = engine.run_send_data(cfg)
    assert result["measured"][-1] > 4.
    assert result["applied_channels"][outputs[0]] == [0.] * 60
    assert json.loads(result["artifacts"]["routing.json"])["actuator"] == outputs[1]
    session = engine.output_start(cfg)
    data = engine.output_next(dict(session=session["session"], count=60))
    assert data["measured"][inputs[0]][-1] > 4.
    assert data["applied_channels"] == result["applied_channels"]


def test_pid_physical_units_follow_the_wired_primary_sensor():
    engine = WebSessionEngine(plant_id="dc_motor")
    engine.board.wiring = dict(actuator="D3", primary="A2", secondary="A1")
    cfg = dict(unit="Speed (rpm)", type="P", setpoint=100., kp=.01)
    with pytest.raises(ValueError, match="primary sensor"):
        engine.pid_live_start(dict(cfg, input_channel="A0"))
    engine.pid_live_start(dict(cfg, input_channel="A2"))
