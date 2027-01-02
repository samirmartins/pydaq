import zipfile
import json
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
from tests_web._server import NODE_BIN, NODE_MODULES, WHEELS_CACHE, PYODIDE_CACHE


@pytest.mark.timeout(180)
def test_phase6_sysid_settings_results_compare_and_offline_search(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    sim_dir = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=sim_dir, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    result_file = tmp_path / "phase6.json"

    with StaticSubpathServer(sim_dir) as srv:
        env = dict(os.environ, NODE_PATH=NODE_MODULES)
        proc = subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web" / "e2e" / "phase6_ident.cjs"), srv.base_url, str(result_file)],
            env=env,
            capture_output=True,
            text=True,
            timeout=160,
        )
        assert proc.returncode == 0, f"Playwright failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    data = json.loads(result_file.read_text(encoding="utf-8"))
    assert data["pageErrors"] == []
    assert data["excitationCount"] == 7
    from pydaq.utils.identification import SELECTION_CHOICES
    assert data["methods"] == [list(item) for item in SELECTION_CHOICES.items()]
    assert data["criterionCount"] == 6
    assert data["basisCount"] == 8
    assert data["katexRendered"] is True
    assert data["hzTabRendered"] is True
    assert data["hsTabRendered"] is True
    assert data["plotCount"] >= 3
    assert data["errRows"] >= 1
    assert data["syspyLen"] > 100
    assert data["offlineCandidates"] >= 4
    assert data["compareCount"] >= 1
    with zipfile.ZipFile(str(result_file) + ".zip") as archive:
        timing = json.loads(archive.read("timing.json"))
        assert timing["excitation"]["recorded_samples"] == len(archive.read("input.dat").splitlines())
        assert timing["sample_period_s"] == .05
        assert "excitation.json" not in archive.namelist()


@pytest.mark.timeout(110)
def test_a_late_identification_fit_cannot_publish_to_a_different_workbench(shared_simulator_bundle):
    from tests_web._server import StaticSubpathServer

    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web/e2e/ident_stale_fit.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=95, check=True,
        )


@pytest.mark.timeout(110)
def test_ordinary_identification_keeps_the_final_collection_plot_separate(shared_simulator_bundle, tmp_path):
    from tests_web._server import StaticSubpathServer

    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web/e2e/ident_finished_plot.cjs"), server.base_url, str(tmp_path)],
            env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=95, check=True,
        )
