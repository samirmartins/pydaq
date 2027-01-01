"""Start fresh model selection only after collecting its independent recording."""
import os
import subprocess
from pathlib import Path

import pytest
from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(180)
def test_fresh_offline_collection_precedes_search(shared_simulator_bundle):
    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN, str(Path(__file__).parent/"e2e"/"offline_precollection.cjs"), server.base_url],
                       check=True, timeout=165, env=dict(os.environ, NODE_PATH=NODE_MODULES))
