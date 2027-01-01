"""Validate release-style signal files and preserve correct output readiness."""

import os
from pathlib import Path
import subprocess

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(120)
def test_signal_files_never_run_a_stale_valid_selection(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "release_signal_file_states.cjs"), server.base_url],
            check=True, timeout=105, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )
