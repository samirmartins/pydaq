"""Every window opens, with and without the NI-DAQmx driver."""

import importlib
import pkgutil

import numpy as np
import pytest
from PySide6.QtWidgets import QWidget

import pydaq.guis
from pydaq.backends import TagSpec
from pydaq.backends.modbus_backend import ModbusBackend, ModbusConfig
from pydaq.guis.industrial_cycle import Data_Driven_Control_Industrial_Window_Dialog
from pydaq.guis.live_identification import LiveIdentificationWindow
from pydaq.guis.multiobjective_identification import ParetoAnalysisWindow, ParetoSetup
from pydaq.guis.offline_identification import OfflineIdentificationWindow
from pydaq.guis.prbs_designer import PRBSTimingSuggestionDialog
from pydaq.pydaq_global import PYDAQ_Global_GUI
from pydaq.system_identification import SystemIdentification
from pydaq.utils import base
from pydaq.utils.identification import IdentificationRecord
from pydaq.utils.live_identification import LiveHistory
from pydaq.utils.prbs_design import suggest_prbs_timing
from pydaq.utils.static_identification import StaticCurve

MODULES = [
    importlib.import_module(f"pydaq.guis.{m.name}")
    for m in pkgutil.iter_modules(pydaq.guis.__path__)
]
WINDOWS = [
    value
    for module in MODULES
    for value in vars(module).values()
    if isinstance(value, type)
    and issubclass(value, QWidget)
    and value.__module__ == module.__name__
    and not value.__name__.startswith("_")  # private classes are parts of a window, not windows
] + [PYDAQ_Global_GUI]


@pytest.mark.parametrize("driver", ["nidaq", "no-nidaq", "no-driver"])
@pytest.mark.parametrize(
    "cls", WINDOWS, ids=lambda c: f"{c.__module__.split('.')[-1]}.{c.__name__}"
)
def test_window_opens(request, qtbot, monkeypatch, cls, driver):
    if driver == "no-driver":
        request.getfixturevalue("no_driver")
    for module in [base, *MODULES]:
        if hasattr(module, "NIDAQ_AVAILABLE"):
            monkeypatch.setattr(module, "NIDAQ_AVAILABLE", driver != "no-nidaq")
    if cls is PRBSTimingSuggestionDialog:
        suggestion = suggest_prbs_timing(0.28, 1.12, 0.05, 5.0, periods=1)
        window = cls(0.28, 1.12, 0.05, 5.0, suggestion)
    elif cls is Data_Driven_Control_Industrial_Window_Dialog:
        backend = ModbusBackend(ModbusConfig())
        window = cls(
            backend,
            TagSpec("PV", "ir:10", "input", unit="%"),
            TagSpec("MV", "hr:10", "output", min_eng=0, max_eng=100, unit="%"),
            None,
        )
    elif cls in (LiveIdentificationWindow, ParetoAnalysisWindow, OfflineIdentificationWindow):
        model = SystemIdentification(degree=1, inp_lag=1, out_lag=1)
        settings = model._comparison_settings(None)
        if cls is LiveIdentificationWindow:
            history = LiveHistory()
            request.addfinalizer(history.close)
            window = cls(model, history, settings, 30)
        else:
            time = np.arange(60) * 0.1
            command = 2 + np.sin(time * 4)
            record = IdentificationRecord(
                command, command * 0.5, time, 0, 0, len(time), (0.1, "simulation"), None
            )
            if cls is ParetoAnalysisWindow:
                setup = ParetoSetup(StaticCurve.from_polynomial([0, 0.5], 1, 3, 12))
                window = cls(model, record, setup, previously_seen=False, settings=settings)
            else:
                window = cls(model, record, settings, previously_seen=False)
    else:
        window = cls()
    qtbot.addWidget(window)
    window.show()
    assert window.isVisible()
    # The PID dialog can only be closed after set_parameters(), which every caller does.
    window._already_closed = True
    window.close()
    qtbot.wait(10)  # run pending canvas redraws while the window exists (matplotlib < 3.10)
