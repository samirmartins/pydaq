import webbrowser

import pytest
from PySide6 import QtWidgets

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


def test_last_acquisition_is_returned_to_the_caller(monkeypatch):
    result = object()

    def run_and_close(*args):
        for widget in QtWidgets.QApplication.topLevelWidgets():
            if isinstance(widget, pydaq_global.PYDAQ_Global_GUI) and widget.isVisible():
                widget.get_ino_placeholder.signals.returned.emit(result)
                widget.close()
        return 0

    monkeypatch.setattr(QtWidgets.QApplication, "exec", run_and_close)
    assert pydaq_global.PydaqGui() is result


def test_each_experiment_returns_to_main_window(window):
    for name in ("get_ino", "get_nidaq", "send_ino", "send_nidaq",
                 "step_ino", "step_nidaq", "lqr_arduino", "lqr_nidaq"):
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
