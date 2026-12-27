import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QSplashScreen

import pydaq
from pydaq import desktop, pydaq_global


def visible_splashes():
    return [
        widget
        for widget in QApplication.topLevelWidgets()
        if isinstance(widget, QSplashScreen) and widget.isVisible()
    ]


def test_desktop_shows_splash_until_the_window_is_ready(monkeypatch, qapp):
    original_init = pydaq_global.PYDAQ_Global_GUI.__init__
    windows = []

    def build_window(self):
        (splash,) = visible_splashes()
        assert splash.message() == "Starting PYDAQ…"
        # The packaged wordmark uses white lettering.
        pixmap = splash.pixmap()
        assert pixmap.toImage().pixelColor(0, 0).lightness() < 110
        QTest.mouseClick(splash, Qt.LeftButton)
        assert splash.isVisible()
        original_init(self)
        windows.append(self)

    def run(*args):
        (window,) = windows
        assert window.isVisible()
        assert window.workbench._precheck_enabled
        assert not visible_splashes()
        window.close()
        return 0

    monkeypatch.setattr(pydaq_global.PYDAQ_Global_GUI, "__init__", build_window)
    monkeypatch.setattr(QApplication, "exec", run)

    assert pydaq._main() is None


def test_desktop_closes_splash_and_reports_startup_failure(monkeypatch, qapp, errors):
    def fail(self):
        assert visible_splashes()
        raise RuntimeError("could not initialize workbench")

    monkeypatch.setattr(pydaq_global.PYDAQ_Global_GUI, "__init__", fail)

    with pytest.raises(SystemExit) as exc:
        pydaq._main()
    assert exc.value.code == 1
    assert not visible_splashes()
    assert "could not initialize workbench" in errors[0]


def test_python_gui_has_no_splash(monkeypatch):
    original_init = pydaq_global.PYDAQ_Global_GUI.__init__

    def build_window(self):
        assert not visible_splashes()
        original_init(self)

    def run(*args):
        QApplication.instance()._pydaq_window.close()
        return 0

    monkeypatch.setattr(pydaq_global.PYDAQ_Global_GUI, "__init__", build_window)
    monkeypatch.setattr(QApplication, "exec", run)
    pydaq.gui()


@pytest.mark.parametrize("during_startup", [True, False])
def test_repeated_launch_notifies_primary_and_recovers_after_crash(qtbot, tmp_path, during_startup):
    env = dict(os.environ, XDG_RUNTIME_DIR=str(tmp_path), PYTHONDONTWRITEBYTECODE="1")
    child = """
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication, QWidget
import pydaq

events = Path(sys.argv[1])
during_startup = sys.argv[2] == 'True'


class Window(QWidget):
    def activateWindow(self):
        (events / 'activated').touch()
        super().activateWindow()

    def showNormal(self):
        (events / 'restored').touch()
        super().showNormal()


def run(*, _window_ready):
    if during_startup:
        (events / 'loading').touch()
        while not (events / 'continue').exists():
            time.sleep(.02)

    app = QApplication.instance()
    window = app._pydaq_window = Window()
    window.showMinimized()
    _window_ready(window)
    (events / 'ready').touch()
    app.exec()


sys.modules['pydaq.pydaq_global'] = SimpleNamespace(PydaqGui=run)
pydaq._main()
"""
    root = Path(pydaq.__file__).resolve().parent.parent
    processes = []

    def launch(code, *args):
        process = subprocess.Popen([sys.executable, "-c", code, *args], cwd=root, env=env)
        processes.append(process)
        return process

    try:
        primary = launch(child, str(tmp_path), str(during_startup))
        phase = "loading" if during_startup else "ready"
        qtbot.waitUntil((tmp_path / phase).exists, timeout=6000)
        repeat = launch("import pydaq; pydaq._main()")
        qtbot.waitUntil(lambda: repeat.poll() is not None, timeout=6000)
        assert repeat.returncode == 0
        (tmp_path / "continue").touch()
        qtbot.waitUntil((tmp_path / "activated").exists, timeout=6000)
        assert (tmp_path / "restored").exists()
        assert primary.poll() is None

        primary.kill()
        primary.wait(timeout=5)
        (tmp_path / "ready").unlink(missing_ok=True)
        restart = launch(child, str(tmp_path), "False")
        qtbot.waitUntil((tmp_path / "ready").exists, timeout=6000)
        assert restart.poll() is None
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)


@pytest.mark.timeout(90)
def test_identification_library_loads_when_the_estimators_are_requested():
    code = """
import sys
from PySide6.QtWidgets import QApplication
from pydaq.pydaq_global import PYDAQ_Global_GUI

app = QApplication([])
window = PYDAQ_Global_GUI()
assert 'sysidentpy' not in sys.modules
for form in (window.getm_arduino_placeholder, window.getm_nidaq_placeholder):
    estimators = form.estimators_handle_dict
    assert estimators['LeastSquares'] == 'LeastSquares'
    assert form.estimators_handle_dict is estimators
assert 'sysidentpy' in sys.modules
"""
    root = Path(pydaq.__file__).resolve().parent.parent
    with subprocess.Popen(
        [sys.executable, "-c", code],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            _, error = process.communicate(timeout=75)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
    assert process.returncode == 0, error


def test_desktop_opens_if_local_ipc_is_unavailable(monkeypatch):
    from pydaq import desktop

    def unavailable(server):
        raise OSError("Local sockets are unavailable")

    def run(*args):
        window = QApplication.instance()._pydaq_window
        assert window.isVisible()
        window.close()
        return 0

    monkeypatch.setattr(desktop, "_listen_for_launches", unavailable)
    monkeypatch.setattr(QApplication, "exec", run)
    assert pydaq._main() is None


@pytest.mark.parametrize("outcome", ["busy", "permission", "connected"])
def test_secondary_launch_respects_the_session_lock(monkeypatch, outcome):
    lock = Mock()
    lock.tryLock.return_value = False
    lock.error.return_value = "denied" if outcome == "permission" else "locked"
    monkeypatch.setattr(
        desktop.QtCore, "QLockFile", Mock(return_value=lock, LockFailedError="locked")
    )
    client = Mock()
    client.waitForConnected.side_effect = [False, outcome == "connected"]
    monkeypatch.setattr(desktop.QtNetwork, "QLocalSocket", Mock(return_value=client))
    monkeypatch.setattr(
        desktop, "time", SimpleNamespace(monotonic=iter([0.0, 0.1, 2.1]).__next__, sleep=Mock())
    )
    server = Mock()
    if outcome == "permission":
        with pytest.raises(OSError, match="Could not lock"):
            desktop._listen_for_launches(server)
        client.connectToServer.assert_not_called()
    elif outcome == "busy":
        with pytest.raises(RuntimeError, match="could not be reached"):
            desktop._listen_for_launches(server)
        assert client.abort.call_count == 2
    else:
        splash = Mock()
        monkeypatch.setattr(desktop, "_make_splash", splash)
        desktop.run_desktop()
        splash.assert_not_called()
        assert client.connectToServer.call_count == 2
    server.listen.assert_not_called()
    lock.unlock.assert_not_called()


def test_launch_during_startup_is_delivered_once_the_window_is_ready(monkeypatch, qapp):
    server, lock, window = Mock(), Mock(), Mock()
    monkeypatch.setattr(desktop.QtNetwork, "QLocalServer", lambda: server)
    monkeypatch.setattr(desktop, "_listen_for_launches", lambda s: lock)
    monkeypatch.setattr(desktop, "_make_splash", Mock())
    monkeypatch.setattr(qapp, "_pydaq_window", None, raising=False)
    server.hasPendingConnections.side_effect = [True, False, True, False]

    def build(_window_ready):
        receive = server.newConnection.connect.call_args.args[0]
        receive()
        window.activateWindow.assert_not_called()
        qapp._pydaq_window = window
        window.isMinimized.return_value = True
        _window_ready(window)
        window.activateWindow.assert_called_once()
        window.isMinimized.return_value = False
        receive()
        window.showNormal.assert_called_once()
        assert window.activateWindow.call_count == window.raise_.call_count == 2

    monkeypatch.setattr(pydaq_global, "PydaqGui", build)
    desktop.run_desktop()
    assert server.nextPendingConnection.return_value.deleteLater.call_count == 2
    server.close.assert_called_once()
    lock.unlock.assert_called_once()
