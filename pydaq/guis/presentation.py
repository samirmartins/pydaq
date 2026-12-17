"""Single opt-in switch while the desktop migration is under validation."""

import os


def workbench_enabled():
    return os.environ.get("PYDAQ_WORKBENCH") == "1"
