"""Pluggable industrial backend abstractions for PYDAQ (OPC UA, Modbus, and extensions)."""

from __future__ import annotations

from pydaq.backends.profiles import (
    SCHEMA_VERSION,
    ConnectionProfile,
    default_profiles_dir,
    delete_profile,
    list_profiles,
    load_profile,
    save_profile,
)
from pydaq.backends.protocol import DeviceBackend, IndustrialTiming
from pydaq.backends.registry import (
    BUILTIN_FAMILIES,
    ENTRY_POINT_GROUP,
    BackendRegistry,
    DeviceFamily,
    default_registry,
    is_modbus_available,
    is_opcua_available,
)
from pydaq.backends.runner import (
    BackendSessionContext,
    benchmark_industrial,
    benchmark_modbus,
    benchmark_opcua,
)
from pydaq.backends.safety import ActuatorGuard, CommunicationWatchdog, InterlockChecker
from pydaq.backends.types import (
    DeviceCapabilities,
    QualityCode,
    SafeStopMode,
    SafeStopPolicy,
    SampleReading,
    TagSpec,
)

OPCUA_AVAILABLE = is_opcua_available()
MODBUS_AVAILABLE = is_modbus_available()
__all__ = [
    "MODBUS_AVAILABLE",
    "OPCUA_AVAILABLE",
    "ActuatorGuard",
    "BUILTIN_FAMILIES",
    "BackendRegistry",
    "BackendSessionContext",
    "CommunicationWatchdog",
    "ConnectionProfile",
    "DeviceBackend",
    "DeviceCapabilities",
    "DeviceFamily",
    "ENTRY_POINT_GROUP",
    "IndustrialTiming",
    "InterlockChecker",
    "QualityCode",
    "SCHEMA_VERSION",
    "SafeStopMode",
    "SafeStopPolicy",
    "SampleReading",
    "TagSpec",
    "benchmark_industrial",
    "benchmark_modbus",
    "benchmark_opcua",
    "default_profiles_dir",
    "default_registry",
    "delete_profile",
    "is_modbus_available",
    "is_opcua_available",
    "list_profiles",
    "load_profile",
    "save_profile",
]
