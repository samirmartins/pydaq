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
    "action, attribute, cls",
    [
        ("actionArduino_3", "firmware_upload", "FirmwareUploadWidget"),
        ("actionArduino_1", "benchmarking", "BenchmarkingWidget"),
        ("actionNIDAQ_1", "benchmarking", "BenchmarkingNIWidget"),
    ],
)
def test_menu_opens_tool(window, action, attribute, cls):
    getattr(window, action).trigger()
    assert type(getattr(window, attribute)).__name__ == cls
    getattr(window, attribute).close()


@pytest.mark.parametrize(
    "action, url",
    [("actionDocumentation", "pydaq.org"), ("actionNIDAQ_3", "ni.com")],
)
def test_menu_opens_website(window, monkeypatch, action, url):
    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    getattr(window, action).trigger()
    assert url in opened[0]


@pytest.mark.parametrize("driver, warnings", [(True, 0), (False, 1)])
def test_missing_driver_warning_shows_once(window, monkeypatch, errors, driver, warnings):
    monkeypatch.setattr(pydaq_global, "NIDAQ_AVAILABLE", driver)
    for _ in range(2):
        window.radioButton_2.setChecked(False)
        window.radioButton_2.setChecked(True)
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


def test_workbench_is_the_only_shell(qtbot, monkeypatch):
    monkeypatch.setenv("PYDAQ_WORKBENCH", "0")
    main = pydaq_global.PYDAQ_Global_GUI()
    qtbot.addWidget(main)
    assert main.centralWidget() is main.workbench.body
    assert not main.findChildren(QtWidgets.QTabWidget)
    assert main.workbench.forms.count() == 14
    assert not main.logo.icon().isNull()
