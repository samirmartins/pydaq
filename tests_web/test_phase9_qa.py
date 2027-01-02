import json
import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
from tests_web._server import NODE_BIN, NODE_MODULES, WHEELS_CACHE


@pytest.mark.timeout(90)
def test_phase9_subpath_axe_accessibility_and_isolation(tmp_path):
    from scripts.build_virtual_lab import build_virtual_lab
    from tests_web._server import StaticSubpathServer

    sim_dir = tmp_path / "virtual-lab"
    build_virtual_lab(output_dir=sim_dir, wheels_dir=WHEELS_CACHE, pyodide_dir=None)
    result_file = tmp_path / "phase9.json"

    with StaticSubpathServer(sim_dir) as srv:
        env = dict(os.environ, NODE_PATH=NODE_MODULES)
        proc = subprocess.run(
            [NODE_BIN, str(REPO_ROOT / "tests_web" / "e2e" / "phase9_axe.cjs"), srv.base_url, str(result_file)],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, f"Playwright axe check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    data = json.loads(result_file.read_text(encoding="utf-8"))
    assert data["pageErrors"] == []
    assert data["subpathUrl"].endswith("/virtual-lab/")
    serious = [v for v in data["violations"] if v["impact"] in ("critical", "serious")]
    assert serious == [], f"Accessibility serious/critical violations: {serious}"
    assert data["desktopNoOverflow"] is True
    assert data["compactNoOverflow"] is True

    # Confirm protected site files remain untouched
    diff = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "status", "--porcelain", "--", "docs", "overrides", "mkdocs.yml", "tests_site"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert diff.stdout.strip() == ""
