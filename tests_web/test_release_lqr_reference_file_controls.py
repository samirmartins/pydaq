"""Compare the released LQR file rows and actual keyboard Browse actions."""

import os
import subprocess
from pathlib import Path

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(90)
def test_reference_editor_file_rows_and_native_picker_actions(shared_simulator_bundle):
    script = Path(__file__).parent / "e2e/release_lqr_reference_file_controls.cjs"
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(script), server.base_url],
            check=True, timeout=75, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )
