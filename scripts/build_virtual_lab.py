"""Build the 100% static browser bundle for PYDAQ Virtual Lab."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VIRTUAL_LAB_DIR = REPO_ROOT / "virtual_lab"
DEFAULT_OUTPUT = VIRTUAL_LAB_DIR / "dist"
MIRROR = VIRTUAL_LAB_DIR / "runtime"
PYODIDE_CORE = (
    "pyodide.mjs", "pyodide.asm.wasm", "pyodide.asm.mjs", "python_stdlib.zip", "pyodide-lock.json",
)
WHEEL_NAMES = (
    "sysidentpy-0.9.2-py3-none-any.whl",
    "control-0.10.2-py3-none-any.whl",
    "pyncbt-0.1.13-py3-none-any.whl",
)
PURE_PYDAQ_TOP_MODULES = (
    "__init__.py",
    "_compat.py",
    "data_acquisition.py",
    "signal_generation.py",
    "open_loop_experiment.py",
    "system_identification.py",
    "get_data.py",
    "send_data.py",
    "step_response.py",
    "get_model.py",
    "pid_control.py",
    "lqr_control.py",
    "data_driven_control.py",
)


def _find_node() -> str:
    found = shutil.which("node")
    if found:
        return found
    raise FileNotFoundError("Node.js executable not found.")


def _find_node_modules() -> Path:
    local = VIRTUAL_LAB_DIR / "node_modules"
    if local.is_dir():
        return local
    raise FileNotFoundError("Run npm ci in virtual_lab before building.")


def _require_files(directory, names):
    for name in names:
        path = directory / name
        if not path.is_file() or not path.stat().st_size:
            raise FileNotFoundError(f"Missing runtime asset: {path}")


def _package_pydaq_zip(destination: Path) -> None:
    pydaq_dir = REPO_ROOT / "pydaq"
    sim_web_dir = VIRTUAL_LAB_DIR / "sim_web"
    worker_py_dir = VIRTUAL_LAB_DIR / "py"

    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in PURE_PYDAQ_TOP_MODULES:
            src = pydaq_dir / name
            if src.is_file():
                zf.write(src, f"pydaq/{name}")

        utils_dir = pydaq_dir / "utils"
        if utils_dir.is_dir():
            for py_file in sorted(utils_dir.glob("*.py")):
                zf.write(py_file, f"pydaq/utils/{py_file.name}")

        virtual_lab_init = VIRTUAL_LAB_DIR / "__init__.py"
        if virtual_lab_init.is_file():
            zf.write(virtual_lab_init, "virtual_lab/__init__.py")
        if sim_web_dir.is_dir():
            for py_file in sorted(sim_web_dir.glob("*.py")):
                zf.write(py_file, f"virtual_lab/sim_web/{py_file.name}")

        if worker_py_dir.is_dir():
            for py_file in sorted(worker_py_dir.glob("*.py")):
                zf.write(py_file, f"pydaq_web_worker/{py_file.name}")


def _render_index_html() -> str:
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>PYDAQ Virtual Lab</title>
  <link rel="icon" type="image/svg+xml" href="./assets/favicon.svg" />
  <link rel="stylesheet" href="./assets/app.css" />
</head>
<body>
  <div id="app-root">
    <main class="vlab-splash" data-runtime-stage="init">
      <div class="startup-panel">
        <img src="./assets/logo-dark.svg" alt="PYDAQ" width="280" height="64" />
        <span id="startup-message" role="status" data-startup-message>Initializing simulation environment…</span>
        <progress aria-label="Loading PYDAQ" max="7" value="0"></progress>
        <button type="button" class="pydaq-btn" data-runtime-retry aria-describedby="startup-message" hidden>Try again</button>
      </div>
    </main>
  </div>
  <script type="module" src="./assets/app.js"></script>
</body>
</html>
"""


def _file_integrity(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return "sha256-" + base64.b64encode(digest.digest()).decode("ascii")


def _offline_manifest(out: Path, app_files: list[str], runtime_integrities: dict[str, str], cache_version: str) -> None:
    template = (VIRTUAL_LAB_DIR / "src" / "worker" / "offline_service_worker.js").read_text(encoding="utf-8")
    files = {**{name: _file_integrity(out / name) for name in sorted(set(app_files))}, **runtime_integrities}
    version = hashlib.sha256((json.dumps(files) + template).encode()).hexdigest()[:24]
    config = {"build": version, "runtime": cache_version, "files": files}
    script = "const manifest = " + json.dumps(config, separators=(",", ":")) + ";\n" + template
    (out / "offline-worker.js").write_text(script, encoding="utf-8")


def build_virtual_lab(
    output_dir: Path | str = DEFAULT_OUTPUT,
    wheels_dir: Path | str | None = None,
    pyodide_dir: Path | str | None = None,
) -> Path:
    """Compile and assemble the complete standalone static PYDAQ simulator site."""
    wheels = Path(wheels_dir or MIRROR / "wheels").resolve()
    runtime = Path(pyodide_dir or MIRROR / "pyodide").resolve()
    _require_files(wheels, WHEEL_NAMES)
    _require_files(runtime, PYODIDE_CORE)
    packages = json.loads((runtime / "pyodide-lock.json").read_text(encoding="utf-8"))["packages"]
    runtime_names = (*PYODIDE_CORE, *(packages[p]["file_name"] for p in ("numpy", "scipy", "micropip", "packaging")))
    _require_files(runtime, runtime_names)
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    assets_dir = out / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    node_bin = _find_node()
    node_modules = _find_node_modules()
    env = dict(os.environ, NODE_PATH=str(node_modules))

    proc = subprocess.run(
        [node_bin, str(VIRTUAL_LAB_DIR / "build.cjs"), str(out)],
        cwd=str(VIRTUAL_LAB_DIR),
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Frontend build failed:\n{proc.stdout}\n{proc.stderr}")

    app_files = [*json.loads(proc.stdout), "assets/pyodide_worker.js", "assets/pydaq_pkg.zip",
                 "assets/favicon.svg", "assets/logo-dark.svg", "assets/workbench-logo.png",
                 "index.html", "runtime-config.json"]
    shutil.copy2(VIRTUAL_LAB_DIR / "src" / "fonts" / "OFL-PYDAQWorkbenchSans.txt",
                 assets_dir / "fonts" / "OFL-PYDAQWorkbenchSans.txt")
    _package_pydaq_zip(assets_dir / "pydaq_pkg.zip")
    shutil.copy2(REPO_ROOT / "logo" / "svg" / "app-icon.svg", assets_dir / "favicon.svg")
    shutil.copy2(REPO_ROOT / "logo" / "svg" / "logo-dark.svg", assets_dir / "logo-dark.svg")
    shutil.copy2(REPO_ROOT / "pydaq" / "uis" / "imgs" / "logo.png", assets_dir / "workbench-logo.png")

    plants_src = VIRTUAL_LAB_DIR / "assets" / "plants"
    if plants_src.is_dir():
        plants_dst = assets_dir / "plants"
        plants_dst.mkdir(parents=True, exist_ok=True)
        for svg_file in sorted(plants_src.glob("*.svg")):
            shutil.copy2(svg_file, plants_dst / svg_file.name)
            app_files.append(f"assets/plants/{svg_file.name}")

    for folder, source, names in (("wheels", wheels, WHEEL_NAMES), ("pyodide", runtime, None)):
        dest = out / folder
        if dest.resolve() == source:
            continue
        dest.mkdir(parents=True, exist_ok=True)
        for path in source.iterdir():
            if not path.is_file() or (names and path.name not in names):
                continue
            target = dest / path.name
            if target.exists() and path.samefile(target):
                continue
            shutil.copy2(path, target)

    runtime_files = sorted([*(f"pyodide/{name}" for name in runtime_names), *(f"wheels/{name}" for name in WHEEL_NAMES)])
    runtime_integrities = {name: _file_integrity(out / name) for name in runtime_files}
    cache_version = hashlib.sha256(json.dumps(runtime_integrities).encode()).hexdigest()[:16]
    runtime_config = {
        "cacheVersion": cache_version,
        "pyodideBaseUrl": "./pyodide/",
        "wheelsBaseUrl": "./wheels/",
        "wheels": {
            "sysidentpy": "sysidentpy-0.9.2-py3-none-any.whl",
            "control": "control-0.10.2-py3-none-any.whl",
            "pyncbt": "pyncbt-0.1.13-py3-none-any.whl",
        },
        "pydaqPkgUrl": "./assets/pydaq_pkg.zip",
    }
    (out / "runtime-config.json").write_text(json.dumps(runtime_config, indent=2), encoding="utf-8")
    (out / "index.html").write_text(_render_index_html(), encoding="utf-8")
    _offline_manifest(out, app_files, runtime_integrities, cache_version)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the static PYDAQ Virtual Lab bundle.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--wheels-dir", type=Path, default=None)
    parser.add_argument("--pyodide-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    out = build_virtual_lab(args.output, wheels_dir=args.wheels_dir, pyodide_dir=args.pyodide_dir)
    print(f"Built static PYDAQ Web Virtual Lab bundle at {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
