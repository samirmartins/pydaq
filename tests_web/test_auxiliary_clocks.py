"""Check real elapsed sampling in live identification, static sweeps and fresh Pareto experiments."""

import os
import subprocess

import pytest

from scripts.build_virtual_lab import build_virtual_lab
from tests_web._server import NODE_BIN, NODE_MODULES, PYODIDE_CACHE, ROOT, WHEELS_CACHE, StaticSubpathServer


@pytest.mark.timeout(90)
def test_auxiliary_experiments_release_only_elapsed_samples(tmp_path):
    sim = tmp_path / "virtual-lab"
    build_virtual_lab(sim, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(sim) as srv:
        subprocess.run([NODE_BIN, str(ROOT / "tests_web/e2e/auxiliary_clocks.cjs"), srv.base_url],
                       env=dict(os.environ, NODE_PATH=NODE_MODULES), check=True, timeout=75)
