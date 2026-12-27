"""Unit tests for BackendRegistry, entry_points plugins, and lazy backend imports."""

from __future__ import annotations

import importlib.metadata
import sys

import pytest

from pydaq.backends import (
    BackendRegistry,
    DeviceFamily,
    is_modbus_available,
    is_opcua_available,
)


def test_registry_builtin_families_and_custom_factory():
    reg = BackendRegistry()
    all_keys = [f.key for f in reg.families(include_industrial=True)]
    classic_keys = [f.key for f in reg.families(include_industrial=False)]
    assert classic_keys == ["arduino", "nidaq"]
    assert all_keys == ["arduino", "nidaq", "opcua", "modbus"]
    assert reg.get_family("opcua").is_industrial is True

    with pytest.raises(KeyError, match="Unknown device family"):
        reg.get_family("unknown")

    reg.register_family(DeviceFamily("mqtt", "MQTT", is_industrial=True, default_unit=""))
    reg.register_factory("mqtt", lambda host: {"host": host})
    assert reg.create("mqtt", "127.0.0.1") == {"host": "127.0.0.1"}


def test_registry_loads_external_entry_points(monkeypatch):
    class FakeEP:
        name = "labjack"

        @staticmethod
        def load():
            return lambda serial: f"labjack:{serial}"

    monkeypatch.setattr(
        importlib.metadata,
        "entry_points",
        lambda *, group=None: [FakeEP()] if group == "pydaq.backends" else [],
    )
    reg = BackendRegistry()
    assert reg.create("labjack", "LJ-1") == "labjack:LJ-1"
    assert reg.get_family("labjack").label == "LABJACK"
    assert reg.load_entry_points() == []

    with pytest.raises(KeyError, match="No backend factory"):
        reg.create("nonexistent")


def test_lazy_imports_do_not_load_asyncua_or_pymodbus_at_startup(monkeypatch):
    monkeypatch.delitem(sys.modules, "asyncua", raising=False)
    monkeypatch.delitem(sys.modules, "pymodbus", raising=False)
    assert is_opcua_available() is True
    assert is_modbus_available() is True
    assert "asyncua" not in sys.modules
    assert "pymodbus" not in sys.modules
