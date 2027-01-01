"""Pytest configuration for the standalone PYDAQ Virtual Lab test suite."""

import gc
import os
import sys
import webbrowser
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parents[1]
for entry in (str(REPO_ROOT), str(REPO_ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import matplotlib.pyplot as plt
import numpy.testing  # noqa: F401
import pytest
import serial
import serial.tools.list_ports

import fakes


def pytest_configure(config):
    if config.option.markexpr != "hardware":
        fakes.install_nidaqmx()


@pytest.fixture(autouse=True)
def sandbox(request, monkeypatch, tmp_path):
    """Isolate every web test from host state while allowing local build and Playwright subprocesses."""
    if request.node.get_closest_marker("hardware"):
        yield
        return
    from PySide6.QtCore import QCoreApplication, QEvent

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    (tmp_path / "Desktop").mkdir()

    def blocked(*args, **kwargs):
        raise AssertionError(f"external access blocked in tests: {args[:1]}")

    port = SimpleNamespace(name="COM1", device="COM1", description="Fake Arduino (COM1)")
    monkeypatch.setattr(serial.tools.list_ports, "comports", lambda *a, **k: [port])
    monkeypatch.setattr(serial, "Serial", blocked)
    monkeypatch.setattr(webbrowser, "open", blocked)
    fakes.board.reset()
    yield
    plt.close("all")
    try:
        from pydaq.guis.realtime_plot import close_all_plot_windows
        close_all_plot_windows()
    except Exception:
        pass
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if not gc.isenabled():
        gc.collect(0)


_SHARED_SIMULATOR = pytest.StashKey()


@pytest.fixture
def shared_simulator_bundle(request, tmp_path_factory):
    """Build identical read-only test assets once per pytest invocation.

    Each test still opens its own HTTP server, browser contexts and experiment state.
    Build mutation, cache integrity and installation checks keep their private builds.
    """
    bundle = request.config.stash.get(_SHARED_SIMULATOR, None)
    if bundle is None:
        from scripts.build_virtual_lab import build_virtual_lab
        from tests_web._server import PYODIDE_CACHE, WHEELS_CACHE

        bundle = tmp_path_factory.mktemp("frozen-web-suite") / "virtual-lab"
        build_virtual_lab(output_dir=bundle, wheels_dir=WHEELS_CACHE, pyodide_dir=PYODIDE_CACHE)
        request.config.stash[_SHARED_SIMULATOR] = bundle
    return bundle
