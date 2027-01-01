import os
import subprocess
from pathlib import Path

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(135)
def test_automatic_ddc_probe_keeps_results_until_manually_dismissed(shared_simulator_bundle):
    sim = shared_simulator_bundle
    with StaticSubpathServer(sim) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).with_name("e2e") / "probe_timing.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES), check=True, timeout=120,
        )
