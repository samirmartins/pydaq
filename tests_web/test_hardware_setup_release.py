"""The virtual Arduino firmware manager retains the released action and close semantics."""
import os
import subprocess
from pathlib import Path

import pytest
from scripts.build_virtual_lab import build_virtual_lab
from tests_web._server import NODE_BIN, NODE_MODULES, PYODIDE_CACHE, WHEELS_CACHE, StaticSubpathServer


@pytest.mark.timeout(120)
def test_firmware_manager_buttons_busy_guard_and_finished_action(tmp_path):
    bundle = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=bundle, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "hardware_setup_release.cjs"), server.base_url],
            check=True, timeout=105, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )


@pytest.mark.timeout(90)
def test_benchmark_is_independent_but_firmware_blocks_the_workbench(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "release_tool_modality.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES),
            check=True,
            timeout=75,
        )


def test_unidentified_virtual_board_needs_an_explicit_matching_model():
    from virtual_lab.sim_web.engine import WebSessionEngine

    engine = WebSessionEngine()
    cfg = dict(device="COM1", fault="unknown_board_model")
    detected = engine.virtual_device_check(cfg)
    assert detected["ok"] and detected["version"] == "PYDAQ4"
    assert not detected.get("board_model")
    assert "not detected" in detected["message"]
    no_model = engine.virtual_device_check(dict(cfg, upload=True))
    assert not no_model["ok"] and no_model["needs_board_model"]
    assert "No firmware written" in no_model["message"]
    wrong_model = engine.virtual_device_check(dict(cfg, upload=True, board_model="Arduino Mega 2560"))
    assert not wrong_model["ok"]
    assert "matching" in wrong_model["message"]
    written = engine.virtual_device_check(dict(cfg, upload=True, board_model="Arduino Uno"))
    assert written["ok"] and written["version"] == "PYDAQ4"
    assert written["board_model"] == "Arduino Uno"


@pytest.mark.timeout(90)
def test_firmware_unknown_model_asks_before_starting_a_virtual_upload(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "release_firmware_unknown_model.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES),
            check=True,
            timeout=75,
        )


@pytest.mark.timeout(90)
def test_ni_diagnostics_keep_keyboard_focus_after_checking(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "release_ni_diagnostic_focus.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES),
            check=True,
            timeout=75,
        )
