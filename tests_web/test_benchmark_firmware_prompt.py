"""Only the user's affirmative choice opens the selected benchmark port in firmware setup."""
import os
import subprocess
from pathlib import Path

import pytest
from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(120)
def test_firmware_prompt_defaults_to_no_and_opens_the_requested_device(shared_simulator_bundle):
    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN,str(Path(__file__).parent/"e2e"/"benchmark_firmware_prompt.cjs"),server.base_url],
                       check=True,timeout=105,env=dict(os.environ,NODE_PATH=NODE_MODULES))
