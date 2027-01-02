"""Verify fixed file references and trajectories through the real LQR workbench."""

import os
import subprocess
from pathlib import Path

import pytest

from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(90)
def test_one_row_reference_file_preserves_duration_and_holds_each_cycle(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e/lqr_fixed_reference_file.cjs"), server.base_url],
            check=True, timeout=75, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )


@pytest.mark.timeout(90)
def test_unequal_reference_trajectories_warn_and_hold_the_shorter_last_row(shared_simulator_bundle):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e/lqr_unequal_reference_files.cjs"), server.base_url],
            check=True, timeout=75, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )


@pytest.mark.parametrize(("source", "expected"), [
    ("1 2 # inline note\n", [[1.0, 2.0]]),
    ("1e0\t2\n 3\t-4.125 # measurement\n", [[1.0, 2.0], [3.0, -4.125]]),
    ("0.125\n0.25\n", [[0.125], [0.25]]),
    ("1 2\r3 4\r", [[1.0, 2.0], [3.0, 4.0]]),
])
def test_release_reader_keeps_native_row_orientation(source, expected):
    import json
    from virtual_lab.py.worker_bootstrap import parse_lqr_reference

    assert json.loads(parse_lqr_reference(source)) == expected


@pytest.mark.parametrize("source", ["", "# header only\n", "junk", "0x1 2", "nan 1", "inf 1", "1 2\n3"])
def test_release_reader_rejects_empty_nonfinite_or_invalid_rows(source):
    from virtual_lab.py.worker_bootstrap import parse_lqr_reference

    with pytest.raises(ValueError):
        parse_lqr_reference(source)
