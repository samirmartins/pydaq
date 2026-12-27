"""Data acquisition and control with PYDAQ."""


def gui():
    """Open the workbench, loading Qt only when requested.

    Standalone scripts receive the last experiment object on close. A PySide6
    host receives the live window. Other Qt bindings require a separate process.
    """
    import sys

    if any(
        binding in sys.modules for binding in ("PyQt5.QtCore", "PyQt6.QtCore", "PySide2.QtCore")
    ):
        import os
        import subprocess

        # Spyder's inline Matplotlib backend may only exist in the kernel.
        env = dict(os.environ, QT_API="pyside6", PYQTGRAPH_QT_LIB="PySide6", MPLBACKEND="Agg")
        command = [sys.executable, "-c", "from pydaq.pydaq_global import PydaqGui; PydaqGui()"]
        return subprocess.Popen(command, env=env)

    from .pydaq_global import PydaqGui

    return PydaqGui()


def _main():
    """Keep experiment objects out of the console script's exit status."""
    from .desktop import run_desktop

    run_desktop()
