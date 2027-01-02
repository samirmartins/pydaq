import gc
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fakes
import matplotlib.pyplot as plt
import numpy as np
import numpy.testing  # noqa: F401  (numpy < 2 runs lscpu on first import, before the sandbox)
import pytest
import serial
import serial.tools.list_ports


def pytest_configure(config):
    # Before any pydaq import: utils/base.py queries the driver when imported.
    if config.option.markexpr != "hardware":
        fakes.install_nidaqmx()


@pytest.fixture(scope="module", autouse=True)
def industrial_timer_resolution(request):
    """Let the Windows scheduler service the simulators' 10 ms update interval."""
    if sys.platform != "win32" or not request.path.stem.startswith(
        (
            "test_industrial_",
            "test_fieldbus_gates_sim",
            "test_modbus_e2e",
            "test_opcua_e2e",
            "test_simulation_notebooks",
        )
    ):
        yield
        return
    from ctypes import windll

    from pydaq.utils import timing

    timer = windll.winmm
    assert timer.timeBeginPeriod(1) == 0
    margin = timing._SLEEP_ERROR_S
    timing._SLEEP_ERROR_S = 0.001 if margin else 0.0
    try:
        yield
    finally:
        timing._SLEEP_ERROR_S = margin
        timer.timeEndPeriod(1)


@pytest.fixture(scope="module", autouse=True)
def collect_qt_cycles_on_main_thread(request):
    """Keep cyclic collection of Qt objects out of experiment worker threads."""
    if request.path.parent.name not in {"gui", "sim"} or not gc.isenabled():
        yield
        return
    gc.disable()
    try:
        yield
    finally:
        gc.enable()
        gc.collect()


@pytest.fixture(autouse=True)
def sandbox(request, monkeypatch, tmp_path):
    """Isolate every test from the real machine: home folder, ports, processes and browser."""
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
    if not request.node.get_closest_marker("fieldbus"):
        monkeypatch.setattr(serial, "Serial", blocked)
    monkeypatch.setattr(subprocess, "run", blocked)
    monkeypatch.setattr(webbrowser, "open", blocked)
    fakes.board.reset()
    yield
    plt.close("all")
    try:
        from pydaq.guis.realtime_plot import close_all_plot_windows

        close_all_plot_windows()
    except Exception:
        pass
    # Flush deleteLater() on the GUI thread before another experiment starts.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if not gc.isenabled():
        gc.collect(0)


@pytest.fixture(autouse=True)
def errors(request, monkeypatch, qapp, tmp_path):
    """No window blocks a test; messages are collected in this list."""
    messages = []
    if request.node.get_closest_marker("hardware"):
        return messages

    from PySide6.QtWidgets import QDialog, QFileDialog, QMenu, QMessageBox

    from pydaq.guis.error_window_gui import Error_window

    monkeypatch.setattr(Error_window, "exec", lambda self: messages.append(self.ui.confirm.text()))
    monkeypatch.setattr(QDialog, "exec", lambda self: 0)
    monkeypatch.setattr(QMenu, "exec", lambda self, *a: None)
    for level in ("warning", "critical", "information"):
        monkeypatch.setattr(
            QMessageBox, level, lambda parent, title, text, *a: messages.append(text)
        )
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: ("", ""))
    return messages


@pytest.fixture
def arduino(monkeypatch):
    fake = fakes.FakeArduino()
    monkeypatch.setattr(serial, "Serial", fake)
    return fake


@pytest.fixture
def nidaq():
    return fakes.board


@pytest.fixture
def no_nidaq(monkeypatch):
    monkeypatch.setattr("pydaq.utils.base.NIDAQ_AVAILABLE", False)


@pytest.fixture
def equal_boards(monkeypatch):
    """Two boards with the same description. Append to the list to plug in another one."""
    ports = [
        SimpleNamespace(name=f"ttyACM{i}", device=f"/dev/ttyACM{i}", description="Arduino Uno")
        for i in (1, 2)
    ]
    monkeypatch.setattr(serial.tools.list_ports, "comports", lambda *a, **k: list(ports))
    return ports


@pytest.fixture
def no_driver(monkeypatch):
    """nidaqmx is installed, but the NI-DAQmx driver is not: any query raises."""
    import nidaqmx

    def local():
        raise OSError("Could not find an installation of NI-DAQmx")

    monkeypatch.setattr(nidaqmx.system.System, "local", staticmethod(local))


@pytest.fixture
def clock(monkeypatch):
    virtual = fakes.Clock()
    monkeypatch.setattr(time, "sleep", virtual.sleep)
    monkeypatch.setattr(time, "perf_counter", virtual.perf_counter)
    monkeypatch.setattr(
        "pydaq.utils.streaming.StopEvent.sleep", lambda self, seconds: virtual.sleep(seconds)
    )
    return virtual


@pytest.fixture
def wait_for_close(monkeypatch, clock):
    """Hold the worker between samples until the plot is closed, so it cannot end the session first."""
    monkeypatch.setattr(
        "pydaq.utils.streaming.StopEvent.sleep", lambda self, seconds: self.wait(0.5)
    )
    for module in ("system_identification", "lqr_control", "signal_generation"):
        monkeypatch.setattr(
            f"pydaq.{module}.precise_sleep_until",
            lambda target, stop_event: not stop_event.wait(0.5),
        )


@pytest.fixture
def native_cli(monkeypatch, tmp_path):
    """An arduino-cli installed on the system, so the firmware tests do not rely on the .exe (M3)."""
    cli_name = "arduino-cli.exe" if sys.platform == "win32" else "arduino-cli"
    path = tmp_path / cli_name
    path.touch()
    real = shutil.which
    monkeypatch.setattr(
        shutil,
        "which",
        lambda name, *a, **k: str(path) if name == "arduino-cli" else real(name, *a, **k),
    )


@pytest.fixture
def bundled_files(monkeypatch):
    """Locate the packaged CLI and sketch on Python 3.9, so the firmware tests can run there (B39)."""
    if sys.version_info >= (3, 10):  # noqa: UP036
        return
    import pydaq
    from pydaq.guis import firmware_arduino_widget as firmware

    root = Path(pydaq.__file__).parent
    monkeypatch.setattr(firmware, "files", lambda package: root.joinpath(*package.split(".")[1:]))


@pytest.fixture
def load(tmp_path):
    """Read a .dat file saved by PyDAQ (directly or in the latest experiment subfolder)."""

    def _read(name):
        direct = tmp_path / name
        if direct.is_file():
            return np.loadtxt(direct)
        matches = sorted(
            p / name for p in tmp_path.iterdir() if p.is_dir() and (p / name).is_file()
        )
        if matches:
            return np.loadtxt(matches[-1])
        return np.loadtxt(direct)

    return _read


EXCITATION_CASES = {
    "prbs": dict(bits=5, seed=101, samples_per_bit=2, low=0.5, high=4.5),
    "aprbs": dict(low=0.5, high=4.5, base=2.5, min_hold=0.08, max_hold=0.28, seed=19),
    "multisine": dict(
        period=1.6,
        frequencies=[1.25, 2.5, 3.75, 5],
        amplitudes=[0.65, 0.55, 0.45, 0.35],
        phases=None,
        bias=2.5,
        seed=19,
    ),
    "chirp": dict(start=0.8, end=8, sweep="linear", duration=1.6, amplitude=2, bias=2.5),
    "band_limited_noise": dict(low_frequency=1, high_frequency=8, rms=0.45, bias=2.5, seed=19),
    "ternary": dict(low=0.5, middle=2.5, high=4.5, hold=0.12, seed=19),
    "double_pulse": dict(
        base=2.5,
        first_level=4.5,
        second_level=0.5,
        lead=0.16,
        first=0.24,
        gap=0.2,
        second=0.24,
        tail=0.36,
    ),
}


@pytest.fixture(params=EXCITATION_CASES)
def excitation_case(request):
    return request.param, EXCITATION_CASES[request.param].copy()
