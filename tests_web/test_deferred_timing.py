import os
import subprocess
from pathlib import Path

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(135)
def test_deferred_experiments_still_run_for_the_requested_duration(shared_simulator_bundle):
    sim = shared_simulator_bundle
    with StaticSubpathServer(sim) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).with_name("e2e") / "deferred_timing.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES), check=True, timeout=120,
        )
