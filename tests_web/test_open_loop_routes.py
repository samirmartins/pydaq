"""Open-loop routing and timestamps for the simulated bench, including native exports."""

import hashlib
import io
import json

import numpy as np
import pytest

from virtual_lab.sim_web import VirtualArduinoBoard, VirtualNidaqBoard
from virtual_lab.sim_web.engine import WebSessionEngine


def test_published_legacy_capture_keeps_the_original_80_pairs_on_both_channels():
    engine = WebSessionEngine()
    engine.select_board("arduino", firmware_version="PYDAQ3")
    cfg = dict(input_channels=["A0", "A1"], output_channels=["D2", "D3"], calculate_pid=False,
               ts=.05, session_duration=4, u_init=0, u_final=5, step_time=1.)
    result = engine.run_step_response(cfg)
    files = result["artifacts"]
    t = np.loadtxt(io.StringIO(files["time.dat"]))
    y = np.loadtxt(io.StringIO(files["output.dat"]))
    u = np.loadtxt(io.StringIO(files["input.dat"]))
    assert t.shape == u.shape == y.shape == (80, 2)
    np.testing.assert_allclose(t[:,0], np.arange(1,81)/20, atol=1e-12)
    np.testing.assert_allclose(t[:,1] - t[:,0], 60e-6, atol=1e-12)
    metadata = json.loads(files["timing.json"])
    assert metadata["clock_model"] == "virtual-legacy-fixture"
    np.testing.assert_allclose(result["time_channels"]["A1"], t[:,1], atol=1e-12)
    for field, cols, names in [("measured_channels", y, ["A0","A1"]), ("applied_channels", u, ["D2","D3"])]:
        for col, name in zip(cols.T,names):
            np.testing.assert_allclose(result[field][name],col,atol=6e-7)
    for arr,scale,digest in [(u,51,"f82a0454db73652a493ae577b429d99a45ce6dd6dfe2b65fc840ddbc3a541bb7"),
                             (y,1023/5,"d3263c275714fcdbb326616917ff49aaa3265443352d59a4abc44cd1d3b74a20")]:
        assert hashlib.sha256(np.rint(arr*scale).astype("<u2").tobytes()).hexdigest() == digest


@pytest.mark.parametrize("board,ts,outputs,pwm,spacing,model", [
    (VirtualArduinoBoard(), .006, ["D3"], True, 3000., "virtual-timer-slots"),
    (VirtualArduinoBoard(), .006, ["D9"], True, 111., "virtual-sequential-adc"),
    (VirtualArduinoBoard(adc_profile="performance"), .05, [], False, 17., "virtual-sequential-adc"),
    (VirtualNidaqBoard(), .05, [], False, 0., "virtual-scan-clock"),
])
def test_scan_clocks_declare_their_model_and_do_not_assume_legacy_adc_spacing(board,ts,outputs,pwm,spacing,model):
    from virtual_lab.sim_web.scan_clock import channel_clock

    chans = ["A1", "A0"] if board.family == "arduino" else ["Dev1/ai1","Dev1/ai0"]
    times, info = channel_clock([ts,2*ts],chans,board,ts,outputs=outputs,pwm=pwm)
    np.testing.assert_allclose(np.array(times[chans[0]]) - times[chans[1]],spacing/1e6)
    assert info["clock_model"] == model


@pytest.mark.parametrize("settings,err", [
    (dict(input_channels=["A0","A1"],calculate_pid=True),"SISO"),
    (dict(input_channels=["A0","A0"]),"distinct"),
    (dict(output_channels=["D3","D3 (PWM)"]),"distinct"),
    (dict(output_channels=[]),"at least one"),
    (dict(output_channels=["D3","D2"],stimulus_kind="sine"),"PWM"),
    (dict(output_channels=["D3","D44"]),"unavailable"),
])
def test_invalid_open_loop_channels_are_rejected_before_running(settings,err):
    with pytest.raises(ValueError,match=err):
        WebSessionEngine().run_step_response(dict(dict(ts=.05,session_duration=.5,calculate_pid=False),**settings))


def test_ni_branches_export_one_column_per_ai_even_with_one_output():
    engine = WebSessionEngine()
    engine.select_board("nidaq")
    run = engine.run_step_response(dict(ts=.05, session_duration=.5, stimulus_kind="sine",
                                       input_channels=["Dev1/ai0","Dev1/ai1"], output_channels=["Dev1/ao0"]))
    assert list(run["applied_channels"]) == ["Dev1/ao0"]
    assert np.loadtxt(io.StringIO(run["artifacts"]["input.dat"])).shape == (10,2)
    np.testing.assert_array_equal(run["time_channels"]["Dev1/ai0"],run["time_channels"]["Dev1/ai1"])


def test_legacy_board_requires_a_firmware_upgrade_for_fast_adc():
    engine = WebSessionEngine()
    engine.select_board("arduino", firmware_version="PYDAQ3", adc_profile="performance")
    with pytest.raises(ValueError, match="PYDAQ4"):
        engine.run_get_data({"ts": .001, "session_duration": .1})


def test_acquisition_rejects_more_than_six_inputs_even_on_mega():
    engine = WebSessionEngine()
    engine.select_board("arduino", port="COM3")
    with pytest.raises(ValueError, match="at most 6"):
        engine.run_get_data({"channels": [f"A{i}" for i in range(7)]})


@pytest.mark.parametrize("channel", ["Dev2/ai0", "Dev1/ai4"])
def test_open_loop_respects_the_selected_ni_device_and_differential_pairs(channel):
    engine = WebSessionEngine()
    engine.select_board("nidaq", device="Dev1", terminal="Diff")
    with pytest.raises(ValueError, match="terminal configuration"):
        engine.run_step_response({"input_channel": channel})


def test_open_loop_rejects_a_step_shorter_than_one_sampling_period():
    with pytest.raises(ValueError, match="at least one period"):
        WebSessionEngine().run_step_response({"ts": .05, "session_duration": .049})
