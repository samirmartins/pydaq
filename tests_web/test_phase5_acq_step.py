import io
import zipfile
import json
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest
from scipy.signal import sosfilt

REPO_ROOT = Path(__file__).resolve().parents[1]
from tests_web._server import NODE_BIN, NODE_MODULES, WHEELS_CACHE, PYODIDE_CACHE


@pytest.mark.timeout(150)
def test_phase5_filters_bode_send_data_and_step_zn(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    sim_dir = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=sim_dir, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    result_file = tmp_path / "phase5.json"

    with StaticSubpathServer(sim_dir) as srv:
        env = dict(os.environ, NODE_PATH=NODE_MODULES)
        proc = subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web" / "e2e" / "phase5_acq_step.cjs"), srv.base_url, str(result_file)],
            env=env,
            capture_output=True,
            text=True,
            timeout=130,
        )
        assert proc.returncode == 0, f"Playwright failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    data = json.loads(result_file.read_text(encoding="utf-8"))
    assert data["pageErrors"] == []
    assert data["fullPinsPresent"] is True
    assert data["bodeDialogOpened"] is True
    assert data["bodeToggledLinear"] is True
    assert data["filterStatsVisible"] is True
    assert data["gdStreamStopPresent"] is True
    assert data["sendDataRan"] is True
    assert data["sendDataOutputOnly"] is True
    assert data["sdStreamStopPresent"] is True
    assert data["stepZnVisible"] is True
    assert float(data["znKp"]) > 0.0

    with zipfile.ZipFile(str(result_file) + ".iir.zip") as archive:
        timing = json.loads(archive.read("timing.json"))
        assert timing["samples"] == len(archive.read("time.dat").splitlines())
        raw, filtered = (np.loadtxt(io.BytesIO(archive.read(name + ".dat")), ndmin=2)
                         for name in ("data", "data_filtered"))
        sos = np.loadtxt(io.BytesIO(archive.read("filter_sos.dat")), delimiter=",", ndmin=2)
        assert raw.shape == filtered.shape == (timing["samples"], len(timing["channels"]))
        assert sos.shape[1] == 6
        np.testing.assert_allclose(sosfilt(sos, raw, axis=0), filtered, atol=1e-7)


@pytest.mark.timeout(90)
def test_generation_holds_samples_in_its_preview_and_rejects_out_of_range_data(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer
    build_virtual_lab(output_dir=tmp_path / "sim", wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(tmp_path / "sim") as srv:
        subprocess.run([NODE_BIN, str(REPO_ROOT / "tests_web/e2e/release_signal_preview.cjs"), srv.base_url],
                       env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=75, check=True)


@pytest.mark.timeout(90)
def test_recording_browser_uses_an_explicitly_selected_directory_or_native_download(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    build_virtual_lab(output_dir=tmp_path / "sim", wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(tmp_path / "sim") as srv:
        subprocess.run([NODE_BIN, str(REPO_ROOT / "tests_web/e2e/recording_destination.cjs"), srv.base_url],
                       env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=75, check=True)


@pytest.mark.timeout(90)
def test_acquisition_graph_matches_the_published_major_and_minor_grid(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    build_virtual_lab(output_dir=tmp_path / "sim", wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(tmp_path / "sim") as srv:
        subprocess.run([NODE_BIN, str(REPO_ROOT / "tests_web/e2e/release_acquisition_grid.cjs"), srv.base_url],
                       env=dict(os.environ, NODE_PATH=NODE_MODULES), timeout=75, check=True)


@pytest.mark.timeout(100)
def test_signal_editor_released_layout_and_keyboard_actions(tmp_path):
    from pydaq.guis.signal_generation_sources import generate_source_waveform
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    sim_dir = tmp_path / "virtual-lab"
    traces = tmp_path / "signal-generation.json"
    build_virtual_lab(output_dir=sim_dir, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
    with StaticSubpathServer(sim_dir) as server:
        proc = subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web/e2e/signal_editor_layout.cjs"), server.base_url, str(traces)],
            env=dict(os.environ, NODE_PATH=NODE_MODULES),
            capture_output=True,
            text=True,
            timeout=85,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
    recordings = json.loads(traces.read_text(encoding="utf-8"))
    assert len(recordings) == 20
    for run in recordings:
        family, kind = run["family"], run["kind"]
        arduino = family == "arduino"
        expected, _ = generate_source_waveform(kind, .05, run["duration"], (0., 5.), run["params"], arduino=arduino)
        # USB-6008 uses the virtual 12-bit output grid; its archived voltage is
        # the applied signal, rather than the unquantized source request.
        if not arduino:
            expected = (np.rint(expected / 5 * 4095) / 4095) * 5
        np.testing.assert_allclose(run["samples"], expected, atol=5e-8, rtol=0, err_msg=f"{family}/{kind}")
        np.testing.assert_array_equal(run["times"], np.arange(len(expected)) * .05)
        if kind == "aprbs":
            assert len(expected) == {101:59, 41:60}[run["params"]["seed"]]


@pytest.mark.timeout(90)
def test_filter_editor_keeps_independent_single_and_band_drafts(shared_simulator_bundle):
    from tests_web._server import StaticSubpathServer

    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web/e2e/filter_editor_drafts.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES),
            check=True,
            timeout=75,
        )


@pytest.mark.timeout(90)
def test_filter_editor_matches_released_single_band_and_iir_geometry(shared_simulator_bundle):
    from tests_web._server import StaticSubpathServer

    with StaticSubpathServer(shared_simulator_bundle) as server:
        subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web/e2e/filter_editor_geometry.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES),
            check=True,
            timeout=75,
        )
