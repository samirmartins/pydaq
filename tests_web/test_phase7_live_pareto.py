import json
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
from tests_web._server import NODE_BIN, NODE_MODULES, WHEELS_CACHE, PYODIDE_CACHE


@pytest.mark.timeout(180)
def test_phase7_live_identification_static_sweep_and_pareto(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    sim_dir = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=sim_dir, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    result_file = tmp_path / "phase7.json"

    with StaticSubpathServer(sim_dir) as srv:
        env = dict(os.environ, NODE_PATH=NODE_MODULES)
        proc = subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web" / "e2e" / "phase7_live_pareto.cjs"), srv.base_url, str(result_file)],
            env=env,
            capture_output=True,
            text=True,
            timeout=160,
        )
        assert proc.returncode == 0, f"Playwright failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    from virtual_lab.sim_web.saved_model import read_saved_model
    import numpy as np

    artifact = json.loads(Path(str(result_file)+".model.json").read_text(encoding="utf-8"))
    predictor = read_saved_model(artifact["content"])
    np.testing.assert_array_equal(predictor.final_model, artifact["terms"])
    np.testing.assert_array_equal(predictor.theta.ravel(), artifact["coefficients"])
    data = json.loads(result_file.read_text(encoding="utf-8"))
    assert data["pageErrors"] == []
    assert data["liveSnapshots"] >= 2
    assert data["liveKept"] is True
    assert data["sweepHasReturn"] is True
    assert float(data["hysteresisGap"]) > 0.15
    assert data["paretoPoints"] >= 3
    assert data["paretoEquilibria"] >= 2
    assert data["ailsRefined"] is True
