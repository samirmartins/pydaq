"""Verify automatic files for fixed identification and an open-loop step."""
import os
import subprocess
from pathlib import Path

import pytest
from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(180)
def test_requested_identification_and_open_loop_files_are_saved_automatically(shared_simulator_bundle):
    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN, str(Path(__file__).parent/"e2e"/"ident_step_autosave.cjs"), server.base_url],
                       check=True, timeout=165, env=dict(os.environ, NODE_PATH=NODE_MODULES))
