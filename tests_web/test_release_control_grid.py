"""Compare the desktop control form geometry to native workbench measurements."""

import os
from pathlib import Path
import subprocess

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(120)
def test_release_control_form_layout_in_hardware(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "release_control_grid.cjs"), server.base_url],
            check=True, timeout=105, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )
