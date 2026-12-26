"""Compatibility imports for scripts written before PYDAQ 0.0.9."""

from . import data_acquisition as _impl
from ._compat import deprecated as _deprecated

_deprecated("pydaq.get_data.GetData", "pydaq.data_acquisition.DataAcquisition")
GetData = _impl.DataAcquisition


def __getattr__(name):
    return getattr(_impl, name)
