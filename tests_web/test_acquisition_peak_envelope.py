"""A plot may reduce its rendered points, never its raw acquired or exported data."""
import os
import subprocess
from zipfile import ZipFile
from pathlib import Path

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, ROOT, StaticSubpathServer


def test_peak_envelope_retains_extrema_gaps_and_actual_clocks_without_altering_raw_samples():
    subprocess.run(
        [NODE_BIN, str(Path(__file__).parent / "e2e" / "peak_envelope.cjs"),
         str(ROOT / "virtual_lab" / "src" / "utils" / "peak_envelope.ts")],
        check=True,
        timeout=15,
        env=dict(os.environ, NODE_PATH=NODE_MODULES),
    )

@pytest.mark.timeout(120)
def test_browser_acquisition_zooms_to_raw_samples_and_exports_all_of_them(tmp_path, shared_simulator_bundle):
    output = tmp_path / "recording.zip"
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e" / "acquisition_peak_zoom.cjs"), server.base_url, str(output)],
            check=True, timeout=105, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )
    with ZipFile(output) as archive:
        time = archive.read("time.dat").splitlines()
        data = archive.read("data.dat").splitlines()
    assert len(time) == len(data) == 6001
    assert all(len(row.split()) == 2 for row in time)
    assert all(len(row.split()) == 2 for row in data)
