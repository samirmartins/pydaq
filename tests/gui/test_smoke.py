"""Every window opens, with and without the NI-DAQmx driver."""

import importlib
import pkgutil

import pytest
from PySide6.QtWidgets import QWidget

import pydaq.guis
from pydaq.pydaq_global import PYDAQ_Global_GUI
from pydaq.utils import base

MODULES = [
    importlib.import_module(f"pydaq.guis.{m.name}") for m in pkgutil.iter_modules(pydaq.guis.__path__)
]
WINDOWS = [
    value
    for module in MODULES
    for value in vars(module).values()
    if isinstance(value, type) and issubclass(value, QWidget) and value.__module__ == module.__name__
    and not value.__name__.startswith("_")  # private classes are parts of a window, not windows
] + [PYDAQ_Global_GUI]


@pytest.mark.parametrize("driver", ["nidaq", "no-nidaq", "no-driver"])
@pytest.mark.parametrize("cls", WINDOWS, ids=lambda c: f"{c.__module__.split('.')[-1]}.{c.__name__}")
def test_window_opens(request, qtbot, monkeypatch, cls, driver):
    if driver == "no-driver":
        request.getfixturevalue("no_driver")
    for module in [base, *MODULES]:
        if hasattr(module, "NIDAQ_AVAILABLE"):
            monkeypatch.setattr(module, "NIDAQ_AVAILABLE", driver != "no-nidaq")
    window = cls()
    qtbot.addWidget(window)
    window.show()
    assert window.isVisible()
    # The PID dialog can only be closed after set_parameters(), which every caller does.
    window._already_closed = True
    window.close()
    qtbot.wait(10)  # run pending canvas redraws while the window exists (matplotlib < 3.10)
