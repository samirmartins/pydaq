import zipfile
import json
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
from tests_web._server import NODE_BIN, NODE_MODULES, WHEELS_CACHE, PYODIDE_CACHE


@pytest.mark.timeout(180)
def test_phase8_pid_lqr_ddc_benchmark_and_hardware_setup(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    sim_dir = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=sim_dir, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    result_file = tmp_path / "phase8.json"

    with StaticSubpathServer(sim_dir) as srv:
        env = dict(os.environ, NODE_PATH=NODE_MODULES)
        proc = subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web" / "e2e" / "phase8_control_tools.cjs"), srv.base_url, str(result_file)],
            env=env,
            capture_output=True,
            text=True,
            timeout=160,
        )
        assert proc.returncode == 0, f"Playwright failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    data = json.loads(result_file.read_text(encoding="utf-8"))
    assert data["pageErrors"] == []
    assert data["pidPlots"] == 3
    assert data["pidLiveApplied"] is True
    assert data["lqrStable"] is True
    assert data["lqrPlots"] == 2
    assert data["ddcRhoVisible"] is True
    assert data["ddcTabSwitched"] is True
    assert data["benchCards"] == 2
    assert data["benchDetailsVisible"] is True
    assert data["benchHasHist"] is False
    assert data["fwRestoredOk"] is True
    assert data["nidaqHardwareDialogOk"] is True
    with zipfile.ZipFile(str(result_file) + ".zip") as archive:
        timing = json.loads(archive.read("timing.json"))
        assert timing["excitation"]["kind"] == "aprbs"
        assert timing["controller_coefficients"]
        from pydaq.utils.excitation import prepare_excitation
        excitation = timing["excitation"]
        applied = prepare_excitation("aprbs", .05, 12, excitation["parameters"], (0., 5.), pwm="round")
        assert len(archive.read("excitation.dat").splitlines()) == len(applied.values) + 1
    with zipfile.ZipFile(str(result_file) + ".lqr.zip") as archive:
        assert json.loads(archive.read("timing.json"))["complete"]
        assert archive.read("x_ref.dat").splitlines() == [b"1,2", b"2,2", b"2,3", b"2,3"]
        assert archive.read("u_eq.dat").splitlines() == [b"0.1", b"0.2", b"0.4", b"0.4"]
    shown = int(Path(str(result_file) + ".count").read_text())
    with zipfile.ZipFile(str(result_file) + ".partial.zip") as archive:
        assert not json.loads(archive.read("timing.json"))["complete"]
        for key in ("control", "output", "error", "states", "time"):
            assert len(archive.read(key + ".dat").splitlines()) == shown
    count = int(Path(str(result_file) + ".ddc.count").read_text())
    with zipfile.ZipFile(str(result_file) + ".ddc.zip") as archive:
        timing = json.loads(archive.read("timing.json"))
        assert timing["collection"]["complete"] and not timing["control"]["complete"]
        assert timing["control"]["samples"] == count
        assert len(archive.read("time.dat").splitlines()) == count
        assert len(archive.read("control_action.dat").splitlines()) == count + 1


@pytest.mark.timeout(90)
def test_published_lqr_plot_after_a_three_second_free_output_run(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    build_virtual_lab(output_dir=tmp_path / "sim", wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(tmp_path / "sim") as server:
        subprocess.run([NODE_BIN, str(REPO_ROOT / "tests_web/e2e/release_lqr_graph.cjs"), server.base_url],
                       env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=75, check=True)


@pytest.mark.timeout(90)
def test_ncbt_edits_waveforms_inside_the_collection_window(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    build_virtual_lab(output_dir=tmp_path / "sim", wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(tmp_path / "sim") as server:
        subprocess.run([NODE_BIN, str(REPO_ROOT / "tests_web/e2e/release_ncbt_signal.cjs"), server.base_url],
                       env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=75, check=True)
