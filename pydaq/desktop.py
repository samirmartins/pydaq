"""Startup for the standalone desktop entry points."""

import hashlib
import os
import sys
import time
import traceback
from pathlib import Path

from PySide6 import QtCore, QtGui, QtNetwork, QtWidgets


def _listen_for_launches(server):
    """Own the desktop endpoint, or notify the process that already owns it."""
    runtime = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.RuntimeLocation)
    session = (
        os.environ.get("WAYLAND_DISPLAY")
        or os.environ.get("DISPLAY")
        or os.environ.get("SESSIONNAME", "")
    )
    identifier = hashlib.sha256(f"{runtime}:{session}".encode()).hexdigest()[:24]
    name = f"pydaq-{identifier}"
    lock = QtCore.QLockFile(str(Path(runtime) / f"{name}.lock"))
    lock.setStaleLockTime(0)
    deadline = time.monotonic() + 2
    socket = QtNetwork.QLocalSocket()
    while not lock.tryLock(0):
        if lock.error() != QtCore.QLockFile.LockFailedError:
            raise OSError("Could not lock the PYDAQ desktop session.")
        socket.connectToServer(name)
        if socket.state() == QtNetwork.QLocalSocket.ConnectedState or socket.waitForConnected(100):
            return None
        socket.abort()
        if time.monotonic() >= deadline:
            raise RuntimeError("The existing PYDAQ instance could not be reached.")
        time.sleep(0.02)

    server.setSocketOptions(QtNetwork.QLocalServer.UserAccessOption)
    # A terminated process can leave its socket behind. Only its successor removes it.
    QtNetwork.QLocalServer.removeServer(name)
    if not server.listen(name):
        lock.unlock()
        raise OSError(server.errorString())
    return lock


class _StartupSplash(QtWidgets.QSplashScreen):
    def mousePressEvent(self, event):
        event.accept()


def _make_splash(app):
    from .uis import resources_1_rc  # noqa: F401

    size = QtCore.QSize(400, 144)
    scale = app.primaryScreen().devicePixelRatio()
    image = QtGui.QPixmap(size * scale)
    image.setDevicePixelRatio(scale)
    image.fill(QtGui.QColor("#122E50"))
    logo = QtGui.QPixmap(":/imgs/imgs/logo.png").scaled(
        QtCore.QSize(280, 64) * scale, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation
    )
    logo.setDevicePixelRatio(scale)
    logo_size = logo.deviceIndependentSize()
    painter = QtGui.QPainter(image)
    painter.drawPixmap(QtCore.QPointF((size.width() - logo_size.width()) / 2, 24), logo)
    painter.fillRect(0, size.height() - 4, size.width(), 4, QtGui.QColor("#55DDD0"))
    painter.end()
    splash = _StartupSplash(image)
    splash.setWindowTitle("Starting PYDAQ")
    splash.showMessage(
        "Starting PYDAQ…", QtCore.Qt.AlignHCenter | QtCore.Qt.AlignBottom, QtGui.QColor("#DAF5F7")
    )
    return splash


def run_desktop():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    server = QtNetwork.QLocalServer()
    splash = lock = None
    activation_pending = False

    def activate():
        nonlocal activation_pending
        window = getattr(app, "_pydaq_window", None)
        if window is None:
            activation_pending = True
            return
        if window.isMinimized():
            window.showNormal()
        window.raise_()
        window.activateWindow()

    def receive_launches():
        while server.hasPendingConnections():
            server.nextPendingConnection().deleteLater()
        activate()

    def window_ready(window):
        splash.finish(window)
        if activation_pending:
            activate()

    try:
        try:
            lock = _listen_for_launches(server)
        except OSError as exc:
            print(f"[PYDAQ] Single-instance startup unavailable: {exc}", file=sys.stderr)
        else:
            if lock is None:
                return

        server.newConnection.connect(receive_launches)
        splash = _make_splash(app)
        splash.show()
        app.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents)

        from .pydaq_global import PydaqGui

        PydaqGui(_window_ready=window_ready)
    except Exception as exc:
        if splash is not None:
            splash.close()
        traceback.print_exc()
        QtWidgets.QMessageBox.critical(None, "PYDAQ startup failed", str(exc))
        raise SystemExit(1) from exc
    finally:
        server.close()
        if lock is not None:
            lock.unlock()
