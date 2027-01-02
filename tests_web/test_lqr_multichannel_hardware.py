"""Native multichannel LQR selects ordered board routes and uses full measured states."""
from io import StringIO
import json
import os
from pathlib import Path
import subprocess

import numpy as np
import pytest

from pydaq.lqr_control import LQRControl
from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize(
    "family,inputs,outputs",
    [
        ("arduino", ["A1", "A0"], ["D5 (PWM)", "D3 (PWM)"]),
        ("nidaq", ["Dev1/ai1", "Dev1/ai0"], ["Dev1/ao1", "Dev1/ao0"]),
    ],
)
def test_multichannel_hardware_matches_native_state_feedback_and_route_order(family, inputs, outputs):
    engine = WebSessionEngine(board_family=family)
    base = dict(A=[[.45, .1], [.02, .31]], B=[[.2, 0], [.1, .3]],
                C=np.eye(2).tolist(), D=(np.eye(2)*.1).tolist(),
                Q=np.eye(2).tolist(), R=np.eye(2).tolist(), mode="hardware",
                input_channels=inputs, output_channels=outputs, x_ref=[.25, .9],
                u_eq=[2., 3.5], ts=.05, session_duration=.5, desktop_archive=True)
    native = LQRControl()
    for key in ("A", "B", "C", "D", "Q", "R"):
        setattr(native, key, base[key])
    native._calculate_lqr_gain()

    actual = engine.run_lqr_control(base)
    np.testing.assert_allclose(actual["design"]["K"], native.K, rtol=1e-12, atol=1e-12)
    states, effort = np.asarray(actual["x"]), np.asarray(actual["inputs"])
    assert states.shape == effort.shape == (11, 2)
    assert np.max(np.abs(states[:, 0]-states[:, 1])) > .1
    expected_e = states - np.array(base["x_ref"])
    expected_effort = np.clip(np.asarray(base["u_eq"])-expected_e@native.K.T, 0., 5.)
    np.testing.assert_allclose(actual["state_error"], expected_e, atol=1e-12)
    np.testing.assert_allclose(effort, expected_effort, atol=1e-12)
    np.testing.assert_allclose(actual["outputs"], states+.1*effort, atol=1e-12)
    assert isinstance(actual["applied_inputs"][0], list) and len(actual["applied_inputs"][0]) == 2
    assert all(0 <= item <= 5 for row in actual["applied_inputs"] for item in row)
    assert actual["applied_inputs"][0][0] != actual["applied_inputs"][0][1]
    timing = json.loads(actual["artifacts"]["timing.json"])
    assert timing["input_channels"] == inputs and timing["output_channels"] == outputs
    assert timing["plant_actuator_output"] == outputs[0] and timing["samples"] == 11 and timing["valid"]
    for name, values in (("states",states),("error",expected_e),("control",effort),("output",actual["outputs"])):
        np.testing.assert_allclose(np.loadtxt(StringIO(actual["artifacts"][name+".dat"])), values, atol=5e-7)

    malformed = dict(base)
    malformed["output_channels"] = outputs[:1]
    with pytest.raises(ValueError, match="output channel"):
        engine.run_lqr_control(malformed)
    malformed["output_channels"] = [outputs[0], outputs[0]]
    with pytest.raises(ValueError, match="distinct"):
        engine.run_lqr_control(malformed)
    malformed["output_channels"] = ["D2", outputs[1]] if family == "arduino" else ["Dev1/ao2", outputs[1]]
    with pytest.raises(ValueError, match="PWM|unavailable"):
        engine.run_lqr_control(malformed)


@pytest.mark.timeout(115)
def test_hardware_lqr_selectors_run_and_archive_both_channels(shared_simulator_bundle):
    from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer

    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e/lqr_multichannel_hardware.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=100, check=True,
        )


@pytest.mark.parametrize("family,inputs,outputs", [
    ("arduino",["A0","A1"],["D3","D5"]),
    ("nidaq",["Dev1/ai0","Dev1/ai1"],["Dev1/ao0","Dev1/ao1"]),
])
def test_multichannel_lqr_disconnect_exports_only_the_confirmed_rows(family,inputs,outputs):
    engine=WebSessionEngine(board_family=family)
    cfg=dict(A=[[.6,0],[0,.5]],B=[[.2,0],[0,.3]],C=np.eye(2).tolist(),
             Q=np.eye(2).tolist(),R=np.eye(2).tolist(),mode="hardware",
             input_channels=inputs,output_channels=outputs,x_ref=[.2,.5],u_eq=[2.,3.],
             ts=.05,session_duration=1.,desktop_archive=True)
    with pytest.raises(ValueError,match="input channel count"):
        engine.lqr_start(dict(cfg,input_channels=inputs[:1]))
    token=engine.lqr_start(cfg)["session"]
    prefix=engine.lqr_next(dict(session=token,count=4))
    engine.set_board_fault("disconnected")
    with pytest.raises(ConnectionError,match="disconnected") as fault:
        engine.lqr_next(dict(session=token,count=2))
    saved=engine.lqr_stop(dict(session=token,error=str(fault.value)))
    timing=json.loads(saved["artifacts"]["timing.json"])
    assert timing["samples"]==4 and not timing["valid"] and not timing["complete"]
    assert "disconnected" in timing["error"] and timing["output_channels"]==outputs
    np.testing.assert_allclose(np.loadtxt(StringIO(saved["artifacts"]["control.dat"])),prefix["inputs"],atol=5e-7)
    assert np.loadtxt(StringIO(saved["artifacts"]["control_time.dat"])).tolist()==pytest.approx(prefix["time"])
