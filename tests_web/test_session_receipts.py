"""Ensure experiment results stay readable until explicitly acknowledged."""

import os
import subprocess

import pytest

from scripts.build_virtual_lab import build_virtual_lab
from tests_web._server import NODE_BIN, NODE_MODULES, PYODIDE_CACHE, ROOT, WHEELS_CACHE, StaticSubpathServer


@pytest.mark.timeout(90)
def test_receipts_survive_the_next_experiment(tmp_path):
    sim = tmp_path / "virtual-lab"
    build_virtual_lab(sim, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(sim) as srv:
        subprocess.run([NODE_BIN, str(ROOT / "tests_web/e2e/session_receipts.cjs"), srv.base_url],
                       env=dict(os.environ, NODE_PATH=NODE_MODULES), check=True, timeout=75)
