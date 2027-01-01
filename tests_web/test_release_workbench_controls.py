"""Verify the released navigation and hardware-header bounds on the actual browser shell."""
import os
import subprocess
from pathlib import Path

import pytest
from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(120)
def test_release_header_and_rail_match_primary_controls_on_both_boards(shared_simulator_bundle):
    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN,str(Path(__file__).parent/"e2e"/"release_workbench_controls.cjs"),server.base_url],
                       check=True,timeout=105,env=dict(os.environ,NODE_PATH=NODE_MODULES))

@pytest.mark.timeout(120)
def test_compact_desktop_client_preserves_the_workbench_at_true_high_dpi(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "release_scaled_workbench.cjs"), server.base_url],
            check=True, timeout=105, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )
