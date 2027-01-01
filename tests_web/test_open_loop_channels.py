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
def test_open_loop_routes_multiple_inputs_and_outputs(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab

    site = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=site, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(site) as server:
        subprocess.run(
            [NODE_BIN, Path(__file__).parent / "e2e/open_loop_channels.cjs", server.base_url, tmp_path / "step.zip"],
            env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=80, check=True,
        )

    with zipfile.ZipFile(tmp_path / "step.zip") as archive:
        t, u, y = (np.loadtxt(io.BytesIO(archive.read(name + ".dat"))) for name in ("time", "input", "output"))
    assert t.shape == u.shape == y.shape == (20, 2)
    np.testing.assert_allclose(np.diff(t, axis=0), .05, atol=1e-8)
    assert np.all(t[:, 1] > t[:, 0])
    np.testing.assert_array_equal(u[:, 0], u[:, 1])
    assert set(u[:, 0]) == {0., 5.}
    assert np.max(np.abs(y[:, 1] - y[:, 0])) > .5
