"""Unit tests for scripts/build_app.py (desktop .exe and .AppImage packager)."""

import importlib.util
import os
import stat
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "build_app.py"


def _load_build_app():
    if not SCRIPT_PATH.is_file():
        pytest.skip("scripts/build_app.py is not present in sparse CI checkouts")
    spec = importlib.util.spec_from_file_location("pydaq_build_app", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_read_version_and_normalize_arch():
    mod = _load_build_app()
    version = mod.read_version(REPO_ROOT)
    assert version and "." in version
    assert mod.normalize_arch("AMD64") == "x86_64"
    assert mod.normalize_arch("x86_64") == "x86_64"
    assert mod.normalize_arch("arm64") == "aarch64"
    assert mod.normalize_arch("aarch64") == "aarch64"


def test_build_pyinstaller_args_windows_and_linux(tmp_path):
    mod = _load_build_app()
    launcher = mod.write_launcher(tmp_path / "build")
    assert launcher.is_file()
    assert "from pydaq import _main" in launcher.read_text(encoding="utf-8")
    assert "_main()" in launcher.read_text(encoding="utf-8")

    win_args = mod.build_pyinstaller_args(
        REPO_ROOT,
        "0.0.8",
        "win32",
        "x86_64",
        launcher=launcher,
        dist_dir=tmp_path / "dist",
        work_dir=tmp_path / "work",
    )
    assert "--onefile" in win_args
    assert "--windowed" in win_args
    assert "PyQt5" in win_args and "--exclude-module" in win_args
    assert "matplotlib" not in win_args  # required transitively by sysidentpy
    assert "PYDAQ-v0.0.8-windows-x86_64" in win_args
    assert "--paths" in win_args and str(REPO_ROOT) in win_args
    assert any("arduino_code.ino;pydaq/arduino_code" in a for a in win_args)
    assert any("favicon.ico" in a for a in win_args)

    linux_args = mod.build_pyinstaller_args(
        REPO_ROOT,
        "0.0.8",
        "linux",
        "x86_64",
        launcher=launcher,
        dist_dir=tmp_path / "dist",
        work_dir=tmp_path / "work",
    )
    assert "--onedir" in linux_args
    assert "--windowed" in linux_args
    assert "pydaq" in linux_args
    assert "--paths" in linux_args and str(REPO_ROOT) in linux_args
    assert any("arduino_code.ino:pydaq/arduino_code" in a for a in linux_args)
    assert any("app-icon.png" in a or "logo.png" in a for a in linux_args)

    for args in (win_args, linux_args):
        metadata = {package for flag, package in zip(args, args[1:]) if flag == "--copy-metadata"}
        assert {"nidaqmx", "nitypes"} <= metadata
        assert ("--collect-all", "asyncua") in set(zip(args, args[1:]))
        assert ("--collect-submodules", "pymodbus") in set(zip(args, args[1:]))
        # Offline and Pareto report exports resolve versions from distribution metadata.
        assert {"sysidentpy", "numpy", "scipy"} <= metadata


def test_build_appdir_creates_desktop_icon_and_executable_apprun(tmp_path):
    mod = _load_build_app()
    bundle = tmp_path / "dist" / "pydaq"
    bundle.mkdir(parents=True)
    (bundle / "pydaq").write_text("#!/bin/sh\necho ok\n", encoding="utf-8")

    icon = REPO_ROOT / "pydaq" / "uis" / "imgs" / "logo.png"
    appdir = mod.build_appdir(bundle, icon, tmp_path / "PYDAQ.AppDir", version="0.0.8")

    assert (appdir / "usr" / "bin" / "pydaq").is_file()
    assert (appdir / "pydaq.png").is_file()
    assert (appdir / ".DirIcon").is_file()

    desktop_text = (appdir / "PYDAQ.desktop").read_text(encoding="utf-8")
    assert "Name=PYDAQ" in desktop_text
    assert "Exec=pydaq" in desktop_text
    assert "Terminal=false" in desktop_text
    assert "X-AppImage-Version=0.0.8" in desktop_text

    apprun = appdir / "AppRun"
    assert apprun.is_file()
    launcher = apprun.read_text(encoding="utf-8")
    assert launcher.startswith("#!/bin/sh\n")
    assert 'exec "$HERE/usr/bin/pydaq" "$@"' in launcher
    if os.name == "posix":  # Windows does not expose the Unix execute bit.
        assert apprun.stat().st_mode & stat.S_IXUSR


def test_dry_run_exits_cleanly():
    mod = _load_build_app()
    assert mod.main(["--dry-run", "--platform", "win32", "--arch", "x86_64"]) == 0
    assert mod.main(["--dry-run", "--platform", "linux", "--arch", "x86_64"]) == 0
