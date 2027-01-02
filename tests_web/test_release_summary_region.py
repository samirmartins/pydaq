"""Keep the hardware action outside the native summary’s scroll region."""
import os
import subprocess
from pathlib import Path

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(120)
def test_native_session_summary_and_fixed_hardware_action_in_every_operation(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "release_summary_region.cjs"), server.base_url],
            check=True, timeout=105, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )
