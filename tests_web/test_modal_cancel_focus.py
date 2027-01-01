"""Escape returns to a guarded trigger only after the stopped experiment releases it."""
import os
import subprocess
from pathlib import Path

import pytest
from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(120)
def test_closing_an_active_step_returns_focus_to_the_original_start_action(shared_simulator_bundle):
    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN,str(Path(__file__).parent/"e2e"/"modal_cancel_focus.cjs"),server.base_url],
                       check=True,timeout=105,env=dict(os.environ,NODE_PATH=NODE_MODULES))
