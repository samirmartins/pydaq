import json
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
from tests_web._server import NODE_BIN, NODE_MODULES, PYODIDE_CACHE, WHEELS_CACHE


@pytest.mark.timeout(90)
def test_phase4_workbench_palette_bench_bar_compact_mode_and_plots(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    sim_dir = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=sim_dir, wheels_dir=WHEELS_CACHE, pyodide_dir=None)
    result_file = tmp_path / "phase4.json"

    with StaticSubpathServer(sim_dir) as srv:
        env = dict(os.environ, NODE_PATH=NODE_MODULES)
        proc = subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web" / "e2e" / "phase4_workbench.cjs"), srv.base_url, str(result_file)],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, f"Playwright failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    data = json.loads(result_file.read_text(encoding="utf-8"))
    assert data["pageErrors"] == []
    # Exact PYDAQ palette tokens
    assert data["railBg"] == "rgb(18, 46, 80)"  # #122E50
    assert data["ctaBg"] == "rgb(0, 94, 93)"    # #005E5D
    assert data["summaryBg"] == "rgb(208, 223, 233)"  # #D0DFE9
    # External lab bench selector is OUTSIDE .pydaq-shell
    assert data["benchOutsideShell"] is True
    assert data["plantCount"] == 4
    assert "solenoid_hysteresis.svg" in data["schematicAfterSwitch"]
    # Device family toggle updates device dropdown & conditioning readout
    assert "USB-6008" in data["nidaqDeviceLabel"]
    assert "±10 V" in data["conditioningText"]
    # Canvas plot toolbar (crosshair, reset, export PNG, legend toggle, PWM axis)
    assert data["hasCanvasPlot"] is True
    assert data["crosshairVisible"] is True
    assert data["pngDataUrlPrefix"] is True
    assert data["legendToggled"] is True
    # Compact mode (< 1150px) collapses sidebar cleanly without overflow
    assert data["compactSummaryHidden"] is True
    assert data["compactNoOverflow"] is True


@pytest.mark.timeout(90)
def test_seven_primary_forms_preserve_the_release_section_positions(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    build_virtual_lab(output_dir=tmp_path / "sim", wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(tmp_path / "sim") as srv:
        subprocess.run([NODE_BIN, str(REPO_ROOT / "tests_web/e2e/primary_release_layout.cjs"), srv.base_url],
                       env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=75, check=True)


@pytest.mark.timeout(90)
def test_lab_discovery_from_every_workbench_operation(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    sim = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=sim, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(sim) as srv:
        subprocess.run([NODE_BIN, str(REPO_ROOT / "tests_web/e2e/lab_discovery.cjs"), srv.base_url],
                       env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=75, check=True)


@pytest.mark.timeout(90)
def test_release_destinations_on_both_boards_and_separate_virtual_diagnostics(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    bundle = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=bundle, wheels_dir=WHEELS_CACHE, pyodide_dir=None)
    with StaticSubpathServer(bundle) as srv:
        subprocess.run([NODE_BIN, str(REPO_ROOT / "tests_web/e2e/release_links.cjs"), srv.base_url],
                       env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=75, check=True)


@pytest.mark.timeout(90)
def test_workbench_uses_the_released_logo_on_both_boards(shared_simulator_bundle):
    from tests_web._server import StaticSubpathServer

    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web" / "e2e" / "workbench_logo.cjs"), server.base_url],
            check=True, timeout=65, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )


@pytest.mark.timeout(90)
def test_lqr_playback_row_matches_the_native_hardware_layout(shared_simulator_bundle):
    from tests_web._server import StaticSubpathServer

    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web/e2e/lqr_playback_layout.cjs"), server.base_url],
            check=True, timeout=75, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )
