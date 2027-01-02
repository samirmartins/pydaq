"""Exercise channel selection through the shipped twin, including the resulting traces."""

import io
import os
import subprocess
import zipfile
from pathlib import Path

import numpy as np
import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, PYODIDE_CACHE, WHEELS_CACHE, StaticSubpathServer


@pytest.mark.timeout(95)
def test_acquisition_routes_selected_inputs_and_obeys_board_limits(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab

    site = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=site, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(site) as server:
        subprocess.run(
            [NODE_BIN, Path(__file__).parent / "e2e/acquisition_channels.cjs", server.base_url, tmp_path / "acquisition.zip"],
            env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=80, check=True,
        )

    with zipfile.ZipFile(tmp_path / "acquisition.zip") as archive:
        t, y = (np.loadtxt(io.BytesIO(archive.read(name + ".dat"))) for name in ("time", "data"))
    assert t.shape == y.shape == (7, 3)
    assert np.all(np.diff(t, axis=1) > 0)
    np.testing.assert_allclose(np.diff(t, axis=0), .05, atol=1e-8)
