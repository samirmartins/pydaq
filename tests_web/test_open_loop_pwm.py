"""Open-loop pin routing at the application boundary, not just the signal generator."""

import os
import subprocess
from pathlib import Path

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, PYODIDE_CACHE, WHEELS_CACHE, StaticSubpathServer


@pytest.mark.timeout(90)
def test_generated_open_loop_uses_pwm_pins_and_preserves_digital_steps(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab

    dest = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=dest, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(dest) as srv:
        subprocess.run([NODE_BIN, str(Path(__file__).parent / "e2e/open_loop_pwm.cjs"), srv.base_url],
                       env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=75, check=True)


@pytest.mark.parametrize("action", ["preview_step_stimulus", "run_step_response"])
def test_analog_open_loop_cannot_silently_threshold_on_a_digital_only_pin(action):
    from virtual_lab.sim_web.engine import WebSessionEngine

    engine = WebSessionEngine()
    with pytest.raises(ValueError, match="D2.*PWM"):
        getattr(engine, action)({"stimulus_kind": "sine", "output_channel": "D2", "ts": .025, "session_duration": 1})


@pytest.mark.parametrize("family,kind,ts,duration,expected", [
    ("arduino", "step", .07, .26, [.07, .14, .21]),
    ("nidaq", "step", .07, .26, [0, .07, .14, .21]),
    ("arduino", "sine", .05, .5, [i * .05 for i in range(1, 10)]),
    ("nidaq", "sine", .05, .5, [i * .05 for i in range(10)]),
    ("arduino", "step", .0200004, .1, [.02, .04, .06, .08, .1]),
])
def test_recordings_keep_only_adc_scans_paired_with_a_held_command(family, kind, ts, duration, expected):
    import numpy as np
    from virtual_lab.sim_web.engine import WebSessionEngine

    engine = WebSessionEngine()
    engine.select_board(family)
    cfg = dict(ts=ts, session_duration=duration, stimulus_kind=kind, calculate_pid=False,
               output_channel="D3" if family == "arduino" else "ao0")
    commands = engine.preview_step_stimulus(cfg)["input"]
    result = engine.run_step_response(cfg)
    np.testing.assert_allclose(result["time"], expected)
    np.testing.assert_allclose(result["input"], commands[:-1] if family == "arduino" else commands)
    assert len(result["output"]) == len(result["artifacts"]["output.dat"].splitlines()) == len(expected)


def test_default_uno_sine_matches_every_pwm_command_and_adc_scan_in_the_published_release():
    """v0.0.9 AppImage with the virtual UNO/RC plant, A0/D3, seed 2026."""
    import hashlib
    import numpy as np
    from virtual_lab.sim_web.engine import WebSessionEngine

    result = WebSessionEngine().run_step_response(dict(ts=.05, session_duration=10, stimulus_kind="sine",
                                                       input_channel="A0", output_channel="D3"))
    np.testing.assert_array_equal(result["time"], np.arange(1, 200) / 20)
    for key, scale, digest in [
        ("input", 51, "14da9a47c44855960fd84525b022f87ae483dd5c299629d8804860416eef4a91"),
        ("output", 1023/5, "59f4f0f4d3ba0b2c32969453912938a8d282fe27d5c6a7a66d47fd24b6d2f627"),
    ]:
        codes = np.rint(np.array(result[key]) * scale).astype("<u2")
        assert hashlib.sha256(codes.tobytes()).hexdigest() == digest


@pytest.mark.parametrize("wave", [[1], [[1, 2], [3, 4]], [0, float("nan")], [0, 5.1], [-1, 0]])
def test_invalid_file_stimuli_do_not_reach_the_arduino(wave):
    from virtual_lab.sim_web.engine import WebSessionEngine

    with pytest.raises(ValueError, match="finite samples|output range"):
        WebSessionEngine().run_step_response(dict(stimulus=dict(kind="file", waveform=wave), output_channel="D3"))


def test_file_stimulus_length_is_independent_of_the_old_session_duration():
    import numpy as np
    from virtual_lab.sim_web.engine import WebSessionEngine

    engine = WebSessionEngine()
    wave = [0., 1.25, 3.8, 5.]
    cfg = dict(ts=.05, session_duration=999, stimulus=dict(kind="file", waveform=wave), output_channel="D3")
    np.testing.assert_allclose(engine.preview_step_stimulus(cfg)["input"], np.rint(np.array(wave)*51)/51)
    result = engine.run_step_response(cfg)
    assert result["time"] == [.05, .1, .15]
    assert result["stimulus_kind"] == "file"
    engine.select_board("nidaq")
    with pytest.raises(ValueError, match="output range"):
        engine.run_step_response(dict(cfg, output_channel="ao0", u_init=1., u_final=4.))
