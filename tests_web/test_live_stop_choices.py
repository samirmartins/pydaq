"""Verify released post-stop choices without granting access to a reserved test."""
import os
import subprocess
from pathlib import Path

import pytest
from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(180)
def test_stopping_live_offers_only_exploratory_followups(shared_simulator_bundle):
    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN, str(Path(__file__).parent/"e2e"/"live_stop_choices.cjs"), server.base_url],
                       check=True, timeout=165, env=dict(os.environ, NODE_PATH=NODE_MODULES))
