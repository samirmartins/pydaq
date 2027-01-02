import os
from pathlib import Path
import subprocess

import numpy as np
import pytest

from virtual_lab.sim_web.engine import WebSessionEngine
from virtual_lab.sim_web.plants import PLANT_SPECS


@pytest.mark.parametrize("plant", list(PLANT_SPECS))
@pytest.mark.parametrize("family", ["arduino", "nidaq"])
@pytest.mark.parametrize("factor", [.5, 1., 2.])
def test_lqr_example_models_are_stabilizing_at_the_selected_period(plant, family, factor):
    eng = WebSessionEngine(plant_id=plant, board_family=family)
    ts = PLANT_SPECS[plant]["default_ts"] * factor
    preset = eng.lqr_example({"plant": plant, "ts": ts})
    a, b, c, d = (np.asarray(preset[key]) for key in ("A", "B", "C", "D"))
    x_ref, u_eq = np.array(preset["x_ref"]), np.array(preset["u_eq"])
    n = len(a)
    assert a.shape == (n, n) and b.shape == (n, 1)
    assert c.shape == (1, n) and d.shape == (1, 1)
    assert n == len(preset["state_labels"])
    assert np.isfinite(a).all() and np.isfinite(b).all()
    assert np.linalg.matrix_rank(np.column_stack([np.linalg.matrix_power(a, i) @ b for i in range(n)])) == n
    np.testing.assert_allclose(a @ x_ref + b @ u_eq, x_ref, atol=2e-11)
    assert eng.design_lqr(preset)["stable"]
    combined = eng.lqr_example({"plant": plant, "ts": 2 * ts})
    np.testing.assert_allclose(combined["A"], a @ a, atol=2e-12)
    np.testing.assert_allclose(combined["B"], a @ b + b, atol=2e-12)


@pytest.mark.parametrize("plant", list(PLANT_SPECS))
@pytest.mark.parametrize("family", ["arduino", "nidaq"])
@pytest.mark.parametrize("factor", [.5, 1., 2.])
def test_lqr_example_tracks_in_simulation_and_on_nonlinear_virtual_bench(plant, family, factor):
    eng = WebSessionEngine(plant_id=plant, board_family=family)
    ts = PLANT_SPECS[plant]["default_ts"] * factor
    preset = eng.lqr_example({"plant": plant, "ts": ts})
    goal = (np.array(preset["C"]) @ preset["x_ref"])[0]
    assert .15 < goal < 4.75
    duration = {"rc_two_stage": 5., "dc_motor": 4.,
                "thermal_rig": 12., "solenoid_hysteresis": 4.}[plant]
    for mode in ("simulation", "hardware"):
        result = eng.run_lqr_control({**preset, "mode": mode, "ts": ts, "session_duration": duration})
        y, u = np.array(result["y"]), np.array(result["u"])
        assert np.isfinite(y).all() and np.isfinite(u).all()
        assert np.min(u) >= eng.board.ao_min and np.max(u) <= eng.board.ao_max
        settled = y[-max(10, round(.2 / ts)):]
        np.testing.assert_allclose(settled.mean(), goal, atol=.065, rtol=.04)
        assert np.mean(np.abs(settled - goal)) < max(.1, .12 * goal)
        assert abs(u[-max(10, round(.2 / ts)):].mean() - preset["u_eq"][0]) < .4


@pytest.mark.timeout(90)
def test_preload_lqr_examples_through_the_matrix_editor(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import NODE_BIN, NODE_MODULES, PYODIDE_CACHE, WHEELS_CACHE, StaticSubpathServer

    sim = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=sim, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(sim) as server:
        subprocess.run([NODE_BIN, str(Path(__file__).with_name("e2e") / "lqr_examples.cjs"), server.base_url],
                       env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=80, check=True)


@pytest.mark.parametrize("period", [0, -.01, np.inf, np.nan])
def test_lqr_preset_requires_a_positive_finite_clock(period):
    with pytest.raises(ValueError, match="finite and positive"):
        WebSessionEngine().lqr_example({"plant": "dc_motor", "ts": period})


def test_missing_lqr_example_never_loads_another_plants_matrices():
    with pytest.raises(ValueError, match="Unknown LQR example"):
        WebSessionEngine().lqr_example({"plant": "missing", "ts": .05})
