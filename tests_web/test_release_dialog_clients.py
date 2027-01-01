"""Check independent AppImage client dimensions and visible actions on both board families."""
import os
import subprocess
from pathlib import Path

import pytest
from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(180)
def test_secondary_windows_use_actual_desktop_client_dimensions(shared_simulator_bundle):
    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN, str(Path(__file__).parent/"e2e"/"release_dialog_clients.cjs"), server.base_url],
                       check=True, timeout=165, env=dict(os.environ, NODE_PATH=NODE_MODULES))
