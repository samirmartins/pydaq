---
title: Installation and compatibility
description: Install PYDAQ with pip, check Python and hardware requirements, and choose a supported workflow for your first experiment.
---
# Installation and compatibility

PYDAQ is a Python package with a desktop graphical interface and Python classes for acquisition, identification and control.

## Install in a virtual environment

Use Python 3.9 or newer for the development version. A modern supported Python release such as 3.11 or 3.13 is recommended; individual dependencies may impose additional requirements.

```console
python -m venv .venv
```

Activate the environment (`.venv\Scripts\activate` on Windows, `source .venv/bin/activate` on Linux or macOS), then install:

```console
python -m pip install pydaq
```

The [published PYDAQ 0.0.7.1 release](https://pypi.org/project/pydaq/0.0.7.1/) declares Python 3.8 or newer; the development configuration raises that minimum to 3.9. This is not a certification of every Python version or operating system. Check the published package metadata and driver requirements for your setup.

## Hardware and operating systems

| Workflow | Requirements |
| --- | --- |
| Arduino | USB/serial access, compatible board and unified firmware. Windows uploader is bundled; use the Arduino IDE for manual flashing on Linux. |
| NI-DAQ | Compatible NI device and [NI-DAQmx driver](https://www.ni.com/en/support/downloads/drivers/download.ni-daq-mx.html). Check NI's supported OS list. |
| Simulation | No physical board for supported control simulations. A working Python/Qt environment is required for the GUI. |

The package uses NumPy, SciPy, Matplotlib, PySide6, PySerial, NI-DAQmx, SysIdentPy and other dependencies declared in its package metadata. NI-DAQ hardware requires the native driver; installing its Python wrapper alone is not sufficient.

## Open the interface

```python
from pydaq.pydaq_global import PydaqGui

PydaqGui()
```

Run the code in a Python session or script on a desktop environment. See the [quickstart](quickstart.md), [Arduino setup](arduino.md), [NI-DAQ setup](nidaq.md) or [offline simulation](simulation.md).
