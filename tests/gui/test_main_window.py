import sys
import webbrowser
from types import SimpleNamespace

import pytest
from PySide6 import QtCore, QtWidgets

import pydaq
from pydaq import pydaq_global


@pytest.fixture
def window(qtbot):
    main = pydaq_global.PYDAQ_Global_GUI()
    qtbot.addWidget(main)
    return main


@pytest.mark.parametrize(
    "board, tool, attribute, cls",
    [
        (0, "setup", "firmware_upload", "FirmwareUploadWidget"),
        (0, "benchmark", "benchmarking", "BenchmarkingWidget"),
        (1, "benchmark", "benchmarking", "BenchmarkingNIWidget"),
    ],
)
def test_tools_open_for_the_selected_board(window, board, tool, attribute, cls):
    window.workbench.family.setCurrentIndex(board)
    getattr(window.workbench, tool)()
    assert type(getattr(window, attribute)).__name__ == cls
    getattr(window, attribute).close()


def test_ni_setup_opens_the_driver_page(window, monkeypatch):
    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    window.workbench.family.setCurrentIndex(1)
    window.workbench.setup()
    assert "ni.com" in opened[0]


@pytest.mark.parametrize("driver, warnings", [(True, 0), (False, 1)])
def test_missing_driver_warning_shows_once(window, monkeypatch, errors, driver, warnings):
    monkeypatch.setattr(pydaq_global, "NIDAQ_AVAILABLE", driver)
    for _ in range(2):
        window.workbench.family.setCurrentIndex(0)
        window.workbench.family.setCurrentIndex(1)
    assert len(errors) == warnings


@pytest.mark.parametrize("entry", ["legacy", "python", "terminal"])
def test_launcher_returns_data_only_to_python_callers(entry, monkeypatch):
    result = object()

    def run_and_close(*args):
        for widget in QtWidgets.QApplication.topLevelWidgets():
            if isinstance(widget, pydaq_global.PYDAQ_Global_GUI) and widget.isVisible():
                widget.get_ino_placeholder.signals.returned.emit(result)
                widget.close()
        return 0

    monkeypatch.setattr(QtWidgets.QApplication, "exec", run_and_close)
    if entry == "terminal":
        assert pydaq._main() is None
    else:
        launch = pydaq_global.PydaqGui if entry == "legacy" else pydaq.gui
        assert launch() is result


@pytest.mark.parametrize("host", ["qt", "ipython"])
def test_hosted_gui_reuses_the_running_loop_and_window(host, qapp, monkeypatch):
    def nested_loop(*args):
        pytest.fail("The host already runs the Qt event loop")

    monkeypatch.setattr(QtWidgets.QApplication, "exec", nested_loop)
    if host == "ipython":
        shell = SimpleNamespace(active_eventloop="qt6")
        monkeypatch.setitem(sys.modules, "IPython", SimpleNamespace(get_ipython=lambda: shell))
        window = pydaq.gui()
    else:
        loop = QtCore.QEventLoop()
        windows = []

        def launch():
            try:
                windows.append(pydaq.gui())
            finally:
                loop.quit()

        QtCore.QTimer.singleShot(0, launch)
        loop.exec()
        window = windows[0]

    assert window.isVisible()
    assert window.workbench._precheck_enabled
    assert pydaq.gui() is window
    assert qapp._pydaq_window
    window.close()
    assert not qapp._pydaq_window


def test_foreign_qt_binding_launches_in_a_separate_process(monkeypatch):
    import os
    import subprocess

    def launch(command, *, env):
        assert command[0] == sys.executable
        assert env["MPLBACKEND"] == "Agg"
        assert env["QT_API"] == "pyside6"
        return process

    process = object()
    monkeypatch.setitem(sys.modules, "PyQt5.QtCore", SimpleNamespace())
    monkeypatch.setenv("MPLBACKEND", "module://matplotlib_inline.backend_inline")
    monkeypatch.setenv("QT_API", "pyqt5")
    monkeypatch.setattr(subprocess, "Popen", launch)
    assert pydaq.gui() is process
    assert os.environ["QT_API"] == "pyqt5"


def test_each_experiment_returns_to_main_window(window):
    for name in (
        "get_ino",
        "get_nidaq",
        "send_ino",
        "send_nidaq",
        "step_ino",
        "step_nidaq",
        "lqr_arduino",
        "lqr_nidaq",
    ):
        form = getattr(window, name + "_placeholder")
        result = object()
        form.signals.returned.emit(result)
        assert window.fetched_object is result


def test_workbench_is_the_only_shell(qtbot):
    main = pydaq_global.PYDAQ_Global_GUI()
    qtbot.addWidget(main)
    assert main.centralWidget() is main.workbench.body
    assert not main.findChildren(QtWidgets.QTabWidget)
    assert main.workbench.forms.count() == 14
    assert main.windowTitle() == "PYDAQ"
    assert not hasattr(main, "radioButton_2")
    assert not main.actions()
    assert not main.logo.icon().isNull()


def test_main_window_owns_all_experiment_forms_without_top_level_leaks(qapp):
    main = pydaq_global.PYDAQ_Global_GUI()
    experiment_forms = (
        main.get_nidaq_placeholder,
        main.send_nidaq_placeholder,
        main.step_nidaq_placeholder,
        main.getm_nidaq_placeholder,
        main.get_ino_placeholder,
        main.send_ino_placeholder,
        main.step_ino_placeholder,
        main.getm_arduino_placeholder,
    )
    destroyed = []
    for form in experiment_forms:
        assert form.parent() is main
        assert not form.isWindow()
        form_name = form.objectName()
        form.destroyed.connect(lambda _obj=None, name=form_name: destroyed.append(name))

    top_levels = QtWidgets.QApplication.topLevelWidgets()
    assert all(form not in top_levels for form in experiment_forms)

    main.close()
    main.deleteLater()
    QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    QtWidgets.QApplication.processEvents()
    assert len(destroyed) == len(experiment_forms)
