"""The workbench saves native generation times, rather than treating Save as an export hint."""
import io
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest
from tests_web._server import NODE_BIN, NODE_MODULES, StaticSubpathServer


@pytest.mark.timeout(120)
def test_save_time_creates_its_own_native_timing_archive_in_both_families(shared_simulator_bundle):
    bundle = shared_simulator_bundle
    with StaticSubpathServer(bundle) as server:
        subprocess.run([NODE_BIN,str(Path(__file__).parent/"e2e"/"signal_timing_archive.cjs"),server.base_url],
                       check=True,timeout=100,env=dict(os.environ,NODE_PATH=NODE_MODULES))


@pytest.mark.timeout(90)
def test_native_signal_file_rows_and_columns_keep_channel_order_and_timing(shared_simulator_bundle, tmp_path):
    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(Path(__file__).parent / "e2e/signal_file_interoperability.cjs"),
             server.base_url, str(tmp_path)],
            check=True, timeout=75, env=dict(os.environ, NODE_PATH=NODE_MODULES),
        )
    for family in ("arduino", "nidaq"):
        actual = (tmp_path / f"{family}-partial-times.dat").read_text()
        released_format = io.StringIO()
        np.savetxt(released_format, np.arange(len(actual.splitlines())) * 0.05)
        assert actual == released_format.getvalue()
        # This is the unmodified v0.0.9 reader's delimiter and numeric type.
        np.testing.assert_array_equal(
            np.loadtxt(tmp_path / f"{family}-native-vector.dat"),
            [[0, 0], [5, 5], [0, 0], [5, 5]],
        )
        np.testing.assert_array_equal(
            np.loadtxt(tmp_path / f"{family}-native-columns.dat"),
            [[0, 5], [5, 0], [0, 5], [5, 0]],
        )
        np.testing.assert_array_equal(
            np.loadtxt(tmp_path / f"{family}-streamed-columns.dat"),
            [[5, 0], [0, 5], [5, 0], [0, 5]],
        )
        np.testing.assert_array_equal(
            np.loadtxt(tmp_path / f"{family}-classic-cr.dat"),
            [[0, 5], [5, 0], [0, 5], [5, 0]],
        )
