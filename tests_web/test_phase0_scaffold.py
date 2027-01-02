import base64
import os
import pickle
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
from tests_web._server import NODE_BIN, NODE_MODULES, WHEELS_CACHE, PYODIDE_CACHE


def _stage_simulator_bundle(tmp_path: Path, include_pyodide: bool = False) -> Path:
    from scripts.build_virtual_lab import build_virtual_lab

    sim_dir = tmp_path / "virtual-lab"
    build_virtual_lab(
        output_dir=sim_dir,
        wheels_dir=WHEELS_CACHE if WHEELS_CACHE.is_dir() else None,
        pyodide_dir=PYODIDE_CACHE if (include_pyodide and PYODIDE_CACHE.is_dir()) else None,
    )
    return sim_dir


def test_static_bundle_builds_with_relative_paths_and_leaves_docs_untouched(tmp_path):
    sim_dir = _stage_simulator_bundle(tmp_path, include_pyodide=False)

    expected = [
        sim_dir / "index.html",
        sim_dir / "runtime-config.json",
        sim_dir / "assets" / "app.js",
        sim_dir / "assets" / "app.css",
        sim_dir / "assets" / "pyodide_worker.js",
        sim_dir / "assets" / "pydaq_pkg.zip",
        sim_dir / "assets" / "favicon.svg",
        sim_dir / "wheels" / "sysidentpy-0.9.2-py3-none-any.whl",
        sim_dir / "wheels" / "control-0.10.2-py3-none-any.whl",
        sim_dir / "wheels" / "pyncbt-0.1.13-py3-none-any.whl",
    ]
    for path in expected:
        assert path.is_file(), f"Missing build artifact: {path}"

    html = (sim_dir / "index.html").read_text(encoding="utf-8")
    # Subpath deployability: no root-relative href="/..." or src="/..."
    assert not re.search(r'(?:href|src)=["\']/(?!/)', html), "Found non-relative URL in index.html"
    assert "./assets/app.js" in html
    assert "./assets/app.css" in html

    # Existing site files must remain unmodified
    diff = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "status", "--porcelain", "--", "docs", "overrides", "mkdocs.yml", "tests_site"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert diff.stdout.strip() == "", f"Protected site files changed: {diff.stdout}"


@pytest.mark.timeout(120)
def test_browser_incremental_layers_and_pyodide_scientific_runtime(tmp_path):
    assert PYODIDE_CACHE.is_dir(), f"Pyodide runtime not found at {PYODIDE_CACHE}"
    assert WHEELS_CACHE.is_dir(), f"Wheels not found at {WHEELS_CACHE}"

    from tests_web._server import StaticSubpathServer

    sim_dir = _stage_simulator_bundle(tmp_path, include_pyodide=True)
    result_file = tmp_path / "phase0_result.json"

    with StaticSubpathServer(sim_dir) as srv:
        env = dict(os.environ, NODE_PATH=NODE_MODULES)
        proc = subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web" / "e2e" / "phase0_runtime.cjs"), srv.base_url, str(result_file)],
            env=env,
            capture_output=True,
            text=True,
            timeout=100,
        )
        assert proc.returncode == 0, f"Playwright failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    import json

    payload = json.loads(result_file.read_text(encoding="utf-8"))
    assert payload["consoleErrors"] == [], f"Console errors: {payload['consoleErrors']}"
    assert payload["pageErrors"] == [], f"Page errors: {payload['pageErrors']}"
    assert payload["splashMs"] < 1000
    assert payload["readyMs"] >= payload["splashMs"]
    visits = {"cold": 0, "warm": 0}
    visit = "cold"
    for path, size in srv.responses:
        if path.endswith("?boot"):
            break
        if path.endswith("?warm"):
            visit = "warm"
        visits[visit] += size
    assert 0 < visits["warm"] < visits["cold"]
    print(f"Splash {payload['splashMs']} ms, ready {payload['readyMs']} ms, warm {payload['warmMs']} ms, "
          f"chart {payload['fps']:.2f} FPS, HTTP response bytes {visits}")
    # Hosted runners may have a different display cadence. Check the local target explicitly.
    if os.environ.get("PYDAQ_CHECK_FPS"):
        assert round(payload["fps"]) >= 60
    assert payload["fps"] > 0
    check = payload["selfCheck"]
    assert check["sysidentpy_version"] == "0.9.2"
    assert check["numpy_version"]
    assert check["scipy_version"]
    assert check["control_ok"] is True
    assert check["pyncbt_ok"] is True
    assert check["fit_err_count"] >= 1
    assert check["fir_len"] == 11

    syspy_bytes = base64.b64decode(check["syspy_b64"])
    assert len(syspy_bytes) > 0
    try:
        import sysidentpy  # noqa: F401
    except ModuleNotFoundError:
        pytest.skip("Host lacks sysidentpy (Pyodide-only wheel); in-browser fit already validated above")
    loaded = pickle.loads(syspy_bytes)
    assert hasattr(loaded, "predict")
    assert hasattr(loaded, "final_model")
    assert len(loaded.err) >= 1


@pytest.mark.timeout(120)
def test_startup_reports_failed_wheel_and_recovers_by_keyboard(tmp_path):
    from tests_web._server import StaticSubpathServer

    with StaticSubpathServer(_stage_simulator_bundle(tmp_path, include_pyodide=True)) as server:
        proc = subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web/e2e/startup_recovery.cjs"), server.base_url],
            env=dict(os.environ, NODE_PATH=NODE_MODULES),
            capture_output=True,
            text=True,
            timeout=100,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
    print(proc.stdout.strip())


def test_default_build_has_complete_local_runtime(tmp_path):
    import json
    from scripts.build_virtual_lab import build_virtual_lab
    out = build_virtual_lab(tmp_path / "clean")
    config = json.loads((out / "runtime-config.json").read_text())
    assert config["pyodideBaseUrl"] == "./pyodide/"
    assert (out / "pyodide/pyodide.asm.wasm").stat().st_size > 0
    for name in config["wheels"].values():
        assert (out / "wheels" / name).stat().st_size > 0


@pytest.mark.parametrize("key", ["wheels_dir", "pyodide_dir"])
def test_incomplete_mirror_fails_before_publishing(tmp_path, key):
    from scripts.build_virtual_lab import build_virtual_lab
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(FileNotFoundError):
        build_virtual_lab(tmp_path / "invalid", **{key: empty})
    assert not (tmp_path / "invalid/index.html").exists()


@pytest.mark.parametrize("name", ["senddata_pins", "model_settings", "offline_search", "workbench_defaults", "final_plots", "decimal_point"])
@pytest.mark.timeout(150)
def test_browser_smoke(tmp_path, name):
    from tests_web._server import StaticSubpathServer

    with StaticSubpathServer(_stage_simulator_bundle(tmp_path)) as server:
        script = Path(__file__).with_name(f"smoke_{name}.cjs")
        result = subprocess.run([NODE_BIN, str(script), server.base_url],
                                env=dict(os.environ, NODE_PATH=NODE_MODULES),
                                capture_output=True, text=True, timeout=135)
    assert result.returncode == 0, result.stdout + result.stderr
