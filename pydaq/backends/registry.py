"""Extensible device-family and backend registry with ``entry_points`` discovery."""

from __future__ import annotations

import importlib.metadata
import importlib.util
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

ENTRY_POINT_GROUP = "pydaq.backends"


@dataclass(frozen=True)
class DeviceFamily:
    """Descriptor for a device family selectable in PYDAQ's Workbench."""

    key: str
    label: str
    is_industrial: bool = False
    needs_firmware_precheck: bool = False
    default_unit: str = "V"


BUILTIN_FAMILIES: tuple[DeviceFamily, ...] = (
    DeviceFamily("arduino", "Arduino", is_industrial=False, needs_firmware_precheck=True),
    DeviceFamily("nidaq", "NI-DAQ", is_industrial=False, needs_firmware_precheck=False),
    DeviceFamily("opcua", "OPC UA", is_industrial=True, default_unit=""),
    DeviceFamily("modbus", "Modbus", is_industrial=True, default_unit=""),
)


def is_opcua_available() -> bool:
    """Return True if ``asyncua`` is importable without importing it eagerly."""
    return importlib.util.find_spec("asyncua") is not None


def is_modbus_available() -> bool:
    """Return True if ``pymodbus`` is importable without importing it eagerly."""
    return importlib.util.find_spec("pymodbus") is not None


class BackendRegistry:
    """Registry of built-in and third-party ``DeviceBackend`` factories."""

    def __init__(self) -> None:
        self._families: dict[str, DeviceFamily] = {f.key: f for f in BUILTIN_FAMILIES}
        self._factories: dict[str, Callable[..., Any]] = {}
        self._plugins_loaded = False

    def register_family(self, family: DeviceFamily) -> None:
        self._families[family.key] = family

    def register_factory(self, key: str, factory: Callable[..., Any]) -> None:
        self._factories[key] = factory

    def load_entry_points(self) -> list[str]:
        """Discover and register external backends declared under ``pydaq.backends``."""
        if self._plugins_loaded:
            return []
        self._plugins_loaded = True
        loaded: list[str] = []
        eps = importlib.metadata.entry_points(group=ENTRY_POINT_GROUP)
        for ep in eps:
            factory = ep.load()
            if getattr(factory, "__name__", None) == "register_backend":
                factory(self)
            else:
                self._factories[ep.name] = factory
            if ep.name not in self._families:
                self._families[ep.name] = DeviceFamily(
                    key=ep.name,
                    label=ep.name.upper(),
                    is_industrial=True,
                    default_unit="",
                )
            loaded.append(ep.name)
        self._plugins_loaded = True
        return loaded

    def families(self, *, include_industrial: bool = True) -> list[DeviceFamily]:
        self.load_entry_points()
        if include_industrial:
            return list(self._families.values())
        return [f for f in self._families.values() if not f.is_industrial]

    def get_family(self, key: str) -> DeviceFamily:
        self.load_entry_points()
        if key not in self._families:
            raise KeyError(f"[PYDAQ] Unknown device family: {key!r}.")
        return self._families[key]

    def create(self, key: str, *args: Any, **kwargs: Any) -> Any:
        if key not in self._factories:
            self.load_entry_points()
        if key not in self._factories:
            raise KeyError(f"[PYDAQ] No backend factory registered for {key!r}.")
        return self._factories[key](*args, **kwargs)


def _create_opcua_backend(*args: Any, **kwargs: Any) -> Any:
    from pydaq.backends.opcua_backend import OpcUaBackend

    return OpcUaBackend(*args, **kwargs)


def _create_modbus_backend(*args: Any, **kwargs: Any) -> Any:
    from pydaq.backends.modbus_backend import ModbusBackend

    return ModbusBackend(*args, **kwargs)


default_registry = BackendRegistry()
default_registry.register_factory("opcua", _create_opcua_backend)
default_registry.register_factory("modbus", _create_modbus_backend)
