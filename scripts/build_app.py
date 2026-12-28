"""Build standalone desktop binaries for PYDAQ (.exe on Windows, .AppImage on Linux).

Usage:
    python scripts/build_app.py
    python scripts/build_app.py --console
    python scripts/build_app.py --dry-run

Requires ``pyinstaller`` (``pip install pyinstaller``). On Linux, ``appimagetool``
is used from PATH or downloaded automatically into ``build/tools/``.
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import urllib.request
from pathlib import Path

APPIMAGETOOL_URL = (
    "https://github.com/AppImage/appimagetool/releases/download/continuous/"
    "appimagetool-{arch}.AppImage"
)


def repo_root() -> Path:
    """Return the repository root directory."""
    return Path(__file__).resolve().parent.parent


def read_version(root: Path | None = None) -> str:
    """Read the project version from pyproject.toml."""
    pyproject = (root or repo_root()) / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    try:
        import tomllib

        return str(tomllib.loads(text)["project"]["version"])
    except ImportError:
        match = re.search(r'^version\s*=\s*"([^"]+)"', text, flags=re.MULTILINE)
        if not match:
            raise ValueError(f"Could not find version in {pyproject}")
        return match.group(1)


def normalize_arch(machine: str | None = None) -> str:
    """Normalize platform.machine() into standard x86_64 / aarch64 labels."""
    raw = (machine or platform.machine()).lower()
    if raw in ("amd64", "x86_64", "x64"):
        return "x86_64"
    if raw in ("arm64", "aarch64"):
        return "aarch64"
    return raw


def write_launcher(build_dir: Path) -> Path:
    """Write a minimal PyInstaller entry script inside build/."""
    build_dir.mkdir(parents=True, exist_ok=True)
    launcher = build_dir / "pydaq_launcher.py"
    launcher.write_text(
        '"""PyInstaller entry point for the PYDAQ desktop application."""\n'
        "import os\n\n"
        'os.environ["QT_API"] = "pyside6"\n'
        'os.environ["PYQTGRAPH_QT_LIB"] = "PySide6"\n'
        'os.environ["MPLBACKEND"] = "Agg"\n\n'
        "from pydaq import _main\n\n"
        'if __name__ == "__main__":\n'
        "    _main()\n",
        encoding="utf-8",
    )
    return launcher


def build_pyinstaller_args(
    root: Path,
    version: str,
    platform_name: str,
    arch: str,
    *,
    launcher: Path,
    dist_dir: Path,
    work_dir: Path,
    console: bool = False,
) -> list[str]:
    """Assemble PyInstaller CLI arguments for Windows (.exe) or Linux (AppDir bundle)."""
    is_windows = platform_name == "win32"
    sep = ";" if is_windows else ":"

    arduino_ino = root / "pydaq" / "arduino_code" / "arduino_code.ino"
    icon_win = root / "pydaq" / "uis" / "imgs" / "favicon.ico"
    app_icon = root / "logo" / "png" / "app-icon.png"
    icon_linux = app_icon if app_icon.is_file() else root / "pydaq" / "uis" / "imgs" / "logo.png"
    icon_path = icon_win if is_windows else icon_linux

    app_name = f"PYDAQ-v{version}-windows-{arch}" if is_windows else "pydaq"

    args = [
        str(launcher),
        "--name",
        app_name,
        "--noconfirm",
        "--clean",
        "--paths",
        str(root),
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(work_dir),
        "--onefile" if is_windows else "--onedir",
        "--console" if console else "--windowed",
        "--icon",
        str(icon_path),
        "--add-data",
        f"{arduino_ino}{sep}pydaq/arduino_code",
        "--add-data",
        f"{icon_win}{sep}pydaq/uis/imgs",
        "--add-data",
        f"{icon_linux}{sep}pydaq/uis/imgs",
        "--collect-submodules",
        "pydaq",
        "--collect-submodules",
        "nidaqmx",
        "--copy-metadata",
        "nidaqmx",
        "--copy-metadata",
        "nitypes",
        "--copy-metadata",
        "sysidentpy",
        "--copy-metadata",
        "numpy",
        "--copy-metadata",
        "scipy",
        "--collect-submodules",
        "sysidentpy",
        "--collect-submodules",
        "pyncbt",
        "--collect-all",
        "asyncua",
        "--collect-submodules",
        "pymodbus",
        "--hidden-import",
        "serial.tools.list_ports",
        "--exclude-module",
        "PyQt5",
        "--exclude-module",
        "PyQt6",
        "--exclude-module",
        "PySide2",
        "--exclude-module",
        "tkinter",
    ]
    if not is_windows:
        conda_expat = Path(sys.prefix) / "lib" / "libexpat.so.1"
        if conda_expat.is_file():
            args.extend(["--add-binary", f"{conda_expat}{sep}."])
    return args


def build_appdir(
    bundle_dir: Path,
    icon_path: Path,
    appdir: Path,
    version: str,
) -> Path:
    """Create a freedesktop-compliant AppDir from a PyInstaller --onedir bundle."""
    if appdir.exists():
        shutil.rmtree(appdir)

    usr_bin = appdir / "usr" / "bin"
    usr_bin.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(bundle_dir, usr_bin, symlinks=True)

    # Icon (both .DirIcon and pydaq.png for desktop integration)
    shutil.copy2(icon_path, appdir / "pydaq.png")
    shutil.copy2(icon_path, appdir / ".DirIcon")

    desktop = appdir / "PYDAQ.desktop"
    desktop.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=PYDAQ\n"
        "Comment=Data Acquisition and Experimental Analysis with Python\n"
        "Exec=pydaq\n"
        "Icon=pydaq\n"
        "Categories=Science;Engineering;Education;\n"
        "Terminal=false\n"
        f"X-AppImage-Version={version}\n",
        encoding="utf-8",
    )

    apprun = appdir / "AppRun"
    apprun.write_text(
        "#!/bin/sh\n"
        'HERE="$(dirname "$(readlink -f "${0}")")"\n'
        'export QT_API="pyside6"\n'
        'export PYQTGRAPH_QT_LIB="PySide6"\n'
        'export MPLBACKEND="Agg"\n'
        'exec "$HERE/usr/bin/pydaq" "$@"\n',
        encoding="utf-8",
    )
    apprun.chmod(apprun.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return appdir


def find_or_download_appimagetool(tools_dir: Path, arch: str) -> Path:
    """Locate appimagetool in PATH or download the continuous release into build/tools/."""
    existing = shutil.which("appimagetool")
    if existing:
        return Path(existing)

    tools_dir.mkdir(parents=True, exist_ok=True)
    tool_path = tools_dir / f"appimagetool-{arch}.AppImage"
    if not tool_path.is_file():
        url = APPIMAGETOOL_URL.format(arch=arch)
        print(f"[PYDAQ] Downloading appimagetool from {url} ...")
        urllib.request.urlretrieve(url, tool_path)
        tool_path.chmod(tool_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return tool_path


def package_appimage(
    appdir: Path,
    output_path: Path,
    tools_dir: Path,
    arch: str,
) -> Path:
    """Invoke appimagetool to pack AppDir into a standalone .AppImage."""
    tool = find_or_download_appimagetool(tools_dir, arch)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, ARCH=arch, APPIMAGE_EXTRACT_AND_RUN="1")
    subprocess.run([str(tool), str(appdir), str(output_path)], env=env, check=True)
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build standalone PYDAQ desktop binary.")
    parser.add_argument("--platform", default=sys.platform, help="Target platform (default: current OS).")
    parser.add_argument("--arch", default=normalize_arch(), help="Target CPU architecture (e.g. x86_64, aarch64).")
    parser.add_argument("--console", action="store_true", help="Keep console window visible (debug builds).")
    parser.add_argument("--skip-appimage", action="store_true", help="On Linux, stop after PyInstaller --onedir.")
    parser.add_argument("--dry-run", action="store_true", help="Print PyInstaller command without executing.")
    opts = parser.parse_args(argv)

    root = repo_root()
    version = read_version(root)
    dist_dir = root / "dist"
    work_dir = root / "build" / "pyinstaller"
    launcher = write_launcher(root / "build")

    pyi_args = build_pyinstaller_args(
        root,
        version,
        opts.platform,
        opts.arch,
        launcher=launcher,
        dist_dir=dist_dir,
        work_dir=work_dir,
        console=opts.console,
    )

    print(f"[PYDAQ] Building v{version} for {opts.platform} ({opts.arch})")
    print("[PYDAQ] PyInstaller args:", " ".join(pyi_args))
    if opts.dry_run:
        return 0

    try:
        import PyInstaller.__main__ as pyinstaller_main
    except ImportError as exc:
        raise SystemExit(
            "[PYDAQ] PyInstaller is required to build binaries. Install it with: pip install pyinstaller"
        ) from exc

    pyinstaller_main.run(pyi_args)

    if opts.platform == "win32":
        exe_path = dist_dir / f"PYDAQ-v{version}-windows-{opts.arch}.exe"
        print(f"[PYDAQ] Built Windows portable executable: {exe_path}")
        return 0

    if opts.platform.startswith("linux") and not opts.skip_appimage:
        bundle_dir = dist_dir / "pydaq"
        app_icon = root / "logo" / "png" / "app-icon.png"
        icon_path = app_icon if app_icon.is_file() else root / "pydaq" / "uis" / "imgs" / "logo.png"
        appdir = build_appdir(bundle_dir, icon_path, root / "build" / "PYDAQ.AppDir", version)
        out_appimage = dist_dir / f"PYDAQ-v{version}-linux-{opts.arch}.AppImage"
        package_appimage(appdir, out_appimage, root / "build" / "tools", opts.arch)
        print(f"[PYDAQ] Built Linux AppImage: {out_appimage}")
        return 0

    print(f"[PYDAQ] Built bundle in: {dist_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
