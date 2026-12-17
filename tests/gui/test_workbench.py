"""Desktop workbench contracts, exercised without opening physical devices."""

from types import SimpleNamespace

import pytest
from PySide6 import QtWidgets

from pydaq.guis import gui_helpers as helpers


def test_refresh_never_substitutes_another_port(qtbot, monkeypatch):
    monkeypatch.setenv("PYDAQ_WORKBENCH", "1")
    combo = QtWidgets.QComboBox()
    qtbot.addWidget(combo)
    ports = [SimpleNamespace(device=name, description="Uno") for name in ("COM1", "COM2")]
    monkeypatch.setattr(helpers, "list_serial_ports", lambda: ports)
    helpers.update_com_ports_combo(combo)
    combo.setCurrentIndex(1)
    ports.pop()
    helpers.update_com_ports_combo(combo)
    assert combo.currentIndex() == -1


def test_ni_refresh_uses_device_identity(qtbot, monkeypatch):
    monkeypatch.setenv("PYDAQ_WORKBENCH", "1")
    combo = QtWidgets.QComboBox()
    qtbot.addWidget(combo)
    devices = [SimpleNamespace(name=name, product_type="USB", product_category="DAQ")
               for name in ("Dev1", "Dev2")]
    system = SimpleNamespace(System=SimpleNamespace(local=lambda: SimpleNamespace(devices=devices)))
    form = SimpleNamespace(device_combo=combo, update_channels=lambda: None)
    form._nidaq_info = lambda: helpers.populate_nidaq_info(form, True, SimpleNamespace(system=system))
    combo.currentIndexChanged.connect(form.update_channels)
    helpers.reload_nidaq_devices(form)
    assert combo.itemText(0) != combo.itemText(1)
    combo.setCurrentIndex(1)
    devices.reverse()
    helpers.reload_nidaq_devices(form)
    assert form.device_names[combo.currentIndex()] == "Dev2"
    devices.pop(0)
    helpers.reload_nidaq_devices(form)
    assert combo.currentIndex() == -1


def test_capabilities_do_not_depend_on_the_board_name():
    from pydaq.guis.workbench import Operation, OPERATIONS

    inputs_only = {"inputs": ("ai0", "ai1")}
    get, send = OPERATIONS[:2]
    assert not get.blocked(inputs_only)
    assert "outputs" in send.blocked(inputs_only)
    assert "terminal" not in inputs_only and "firmware" not in inputs_only
    assert not Operation("file", "Replay", "Tools", (), ()).blocked({})


@pytest.fixture
def desk(qtbot, monkeypatch):
    from pydaq.pydaq_global import PYDAQ_Global_GUI

    monkeypatch.setenv("PYDAQ_WORKBENCH", "1")
    window = PYDAQ_Global_GUI()
    qtbot.addWidget(window)
    window.show()
    return window.workbench


def test_revisit_preserves_form_and_summary(desk, qtbot):
    form = desk.window.get_ino_placeholder
    form.Ts_in.setValue(0.02)
    assert "50 Hz" in desk.summary.text()
    desk.family.setCurrentIndex(1)
    assert desk.form is desk.window.get_nidaq_placeholder
    desk.family.setCurrentIndex(0)
    assert desk.form is form and form.Ts_in.value() == 0.02
    desk.window.resize(800, 540)
    qtbot.waitUntil(desk.summary.isHidden)
    assert form.start_get_data.isVisible()
    assert form.device_combo.isVisible()
