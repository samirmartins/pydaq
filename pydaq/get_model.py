"""Compatibility imports for scripts written before PYDAQ 0.0.9."""

from . import system_identification as _impl
from ._compat import deprecated as _deprecated

_deprecated("pydaq.get_model.GetModel", "pydaq.system_identification.SystemIdentification")
GetModel = _impl.SystemIdentification

__all__ = ["GetModel", *(name for name in vars(_impl) if not name.startswith("_"))]


def __getattr__(name):
    return getattr(_impl, name)
