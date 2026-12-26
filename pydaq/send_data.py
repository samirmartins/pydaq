"""Compatibility imports for scripts written before PYDAQ 0.0.9."""

from . import signal_generation as _impl
from ._compat import deprecated as _deprecated

_deprecated("pydaq.send_data.SendData", "pydaq.signal_generation.SignalGeneration")
SendData = _impl.SignalGeneration


def __getattr__(name):
    return getattr(_impl, name)
