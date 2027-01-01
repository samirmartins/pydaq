"""Real Chromium coverage for a warm installation starting without a network."""

import os
import subprocess
from pathlib import Path
from shutil import copytree

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(120)
def test_warm_subpath_starts_a_new_scientific_session_fully_offline(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "offline_startup.cjs"), server.base_url],
            check=True, timeout=105, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )


@pytest.mark.timeout(120)
def test_offline_install_rejects_inconsistent_deployment_without_controlling_sibling(shared_simulator_bundle, tmp_path):
    relative_plant = "assets/plants/thermal_rig.svg"
    staged = tmp_path / "nested" / "virtual-lab"
    copytree(shared_simulator_bundle, staged)
    (staged / relative_plant).write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    sibling = staged.parent / "sibling"
    sibling.mkdir()
    (sibling / "index.html").write_text("<p>Independent page</p>", encoding="utf-8")
    with StaticSubpathServer(staged) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "offline_install_failure.cjs"),
             server.base_url, str(shared_simulator_bundle / relative_plant), str(staged / relative_plant)],
            check=True, timeout=105, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )
