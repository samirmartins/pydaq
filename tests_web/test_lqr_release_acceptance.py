"""Verify LQR browser recordings against the released numerical experiment."""

import json
from pathlib import Path

import numpy as np
import pytest

from pydaq.lqr_control import LQRControl
from virtual_lab.sim_web.engine import WebSessionEngine


@pytest.mark.parametrize("board,output_mode", [("arduino", "arduino_pwm"), ("nidaq", "free")])
def test_lqr_archive_reopens_like_released_two_state_experiment(board, output_mode, tmp_path):
    matrices = dict(A=[[.84, .04], [0., .7]], B=[[.08, .03], [.02, .12]],
                    C=[[1., 0.], [0., 1.]], D=[[.01, 0.], [0., .02]],
                    Q=[[1., 0.], [0., 2.]], R=[[.04, 0.], [0., .02]])
    ts, duration = .05, 3.
    desktop = LQRControl(ts=ts, session_duration=duration, plot_mode="no", save=True)
    for key, value in matrices.items():
        setattr(desktop, key, value)
    desktop.x_ref = [4., 8.]
    desktop.u_eq = [.09, .2]
    desktop.use_reference = True
    desktop.output_mode = output_mode
    desktop.plot_prefs = dict.fromkeys(("y", "x", "e", "u"), False)
    desktop.path = str(tmp_path / "native")
    Path(desktop.path).mkdir()
    desktop.simulate_lqr()
    native = Path(desktop.path)

    engine = WebSessionEngine(board_family=board)
    result = engine.run_lqr_control(dict(matrices, ts=ts, session_duration=duration,
                                        mode="simulation", output_mode=output_mode, desktop_archive=True,
                                        x_ref=desktop.x_ref, u_eq=desktop.u_eq))
    assert len(result["time"]) == 61
    np.testing.assert_allclose(result["design"]["K"], desktop.K, rtol=0, atol=1e-14)
    files = result["artifacts"]
    for name in ("time", "states", "error", "control", "output"):
        source = native / (name + ".dat")
        assert files[source.name] == source.read_text(encoding="utf-8")
        assert len(np.loadtxt(source, ndmin=2)) == 61
    assert json.loads(files["timing.json"]) == json.loads((native / "timing.json").read_text())
    assert set(files).difference(path.name for path in native.iterdir()) == {"x_ref.dat", "u_eq.dat"}
    legacy = engine.lqr_export({})
    assert legacy["states.dat"].splitlines()[0] == "0,0"
    assert legacy["x_ref.dat"] == files["x_ref.dat"]
    assert legacy["u_eq.dat"] == files["u_eq.dat"]
