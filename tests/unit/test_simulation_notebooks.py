"""Automated validation for PYDAQ example notebooks.

- Executes every code cell in ``examples/simulation/*.ipynb`` headlessly to
  ensure offline tutorials stay synchronized with the codebase.
- Validates JSON structure, Python AST syntax, and safe Arduino pin usage
  across all notebooks in ``examples/``.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = REPO_ROOT / "examples"
SIM_NOTEBOOKS = sorted((EXAMPLES_DIR / "simulation").glob("*.ipynb"))
ALL_NOTEBOOKS = sorted(EXAMPLES_DIR.rglob("*.ipynb"))
ARDUINO_NOTEBOOKS = sorted((EXAMPLES_DIR / "hardware").glob("*.ipynb"))


@pytest.mark.parametrize("nb_path", SIM_NOTEBOOKS, ids=lambda p: p.name)
def test_simulation_notebook_executes_cleanly(nb_path: Path, monkeypatch):
    """Every offline simulation notebook must execute top-to-bottom without errors."""
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    monkeypatch.setattr(plt, "show", lambda *args, **kwargs: plt.close("all"))
    monkeypatch.chdir(nb_path.parent)

    namespace: dict = {"__name__": "__main__"}
    code_cells = [c for c in nb.get("cells", []) if c.get("cell_type") == "code"]
    assert code_cells, f"{nb_path.name} has no code cells"

    try:
        for idx, cell in enumerate(code_cells):
            source = "".join(cell.get("source", []))
            if not source.strip():
                continue
            exec(compile(source, f"{nb_path.name}#cell{idx}", "exec"), namespace)
        if "industrial_simulation" in nb_path.name:
            pid = namespace["pid"]
            assert namespace["pv_hist"][-1] == pytest.approx(pid.feedback_calibrated)
            assert pid.measurement_time >= 1.8
            assert max(namespace["pv_hist"]) > min(namespace["pv_hist"])
            assert pid.industrial_timing.safe_stop_results
    finally:
        server = namespace.get("server")
        if server is not None:
            server.stop()
        plt.close("all")


@pytest.mark.parametrize("nb_path", ALL_NOTEBOOKS, ids=lambda p: str(p.relative_to(EXAMPLES_DIR)))
def test_all_notebooks_have_valid_python_syntax(nb_path: Path):
    """Every code cell in every example notebook must parse as valid Python."""
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    assert nb.get("nbformat") == 4
    code_cells = [c for c in nb.get("cells", []) if c.get("cell_type") == "code"]
    assert code_cells, f"{nb_path} has no code cells"

    for idx, cell in enumerate(code_cells):
        source = "".join(cell.get("source", []))
        ast.parse(source, filename=f"{nb_path.name}#cell{idx}")


@pytest.mark.parametrize("nb_path", ARDUINO_NOTEBOOKS, ids=lambda p: p.name)
def test_arduino_notebooks_never_use_uart_pins_d0_d1(nb_path: Path):
    """Arduino example code must never assign protected UART pins D0 or D1."""
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    for cell in nb.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        source = "".join(cell.get("source", []))
        assert '"D0"' not in source and "'D0'" not in source, (
            f"Protected UART pin D0 used in {nb_path.name}"
        )
        assert '"D1"' not in source and "'D1'" not in source, (
            f"Protected UART pin D1 used in {nb_path.name}"
        )


def test_examples_describe_the_workbench_not_the_old_menus():
    """The desktop GUI has a rail and Tools, not Arduino/NIDAQ menus or tabs."""
    old = ("Arduino -> ", "NIDAQ -> ", "top menu", " tabs")
    texts = {EXAMPLES_DIR / "README.md": (EXAMPLES_DIR / "README.md").read_text(encoding="utf-8")}
    for nb_path in ALL_NOTEBOOKS:
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        texts[nb_path] = "".join(
            "".join(c["source"]) for c in nb["cells"] if c["cell_type"] == "markdown"
        )
    stale = [(path.name, word) for path, text in texts.items() for word in old if word in text]
    assert not stale
