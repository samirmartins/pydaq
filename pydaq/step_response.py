"""Compatibility imports for scripts written before PYDAQ 0.0.9."""

from . import open_loop_experiment as _impl
from ._compat import deprecated as _deprecated

_deprecated("pydaq.step_response.StepResponse", "pydaq.open_loop_experiment.OpenLoopExperiment")
StepResponse = _impl.OpenLoopExperiment
OpenLoopExperiment = _impl.OpenLoopExperiment

__all__ = ["StepResponse", *(name for name in vars(_impl) if not name.startswith("_"))]


def __getattr__(name):
    return getattr(_impl, name)
