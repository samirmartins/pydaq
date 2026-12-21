---
title: Installation and compatibility
description: Install PYDAQ with pip, check Python and hardware requirements, and choose a supported workflow for your first experiment.
---
# Installation and compatibility

PYDAQ is a Python package with a desktop graphical interface and Python classes for acquisition, identification and control.

## Desktop downloads

Get the Windows executable or Linux AppImage from the [latest GitHub release](https://github.com/samirmartins/pydaq/releases/latest). Both desktop builds are for x86-64 systems.

## Install in a virtual environment

PYDAQ requires **Python 3.10 or newer**. The CI matrix covers Python 3.10, 3.13, and 3.14 on Linux and Windows. Individual dependencies may impose additional requirements.

```console
python -m venv .venv
```

Activate the environment (`.venv\Scripts\activate` on Windows, `source .venv/bin/activate` on Linux or macOS), then install:

```console
python -m pip install pydaq
```

To check which version is installed, run `python -m pip show pydaq`.

## Hardware and operating systems

| Workflow | Requirements |
| --- | --- |
| Arduino | USB/serial access, compatible board and unified firmware. Automated GUI uploader works on both Windows and Linux (`arduino-cli` is downloaded on demand or detected on `PATH`); manual Arduino IDE flashing is also supported. |
| NI-DAQ | Compatible NI device and [NI-DAQmx driver](https://www.ni.com/en/support/downloads/drivers/download.ni-daq-mx.html). Check NI's supported OS list. |
| Simulation | No physical board for supported control simulations. A working Python/Qt environment is required for the GUI. |

The package uses `numpy`, `scipy`, `pyqtgraph`, `pyserial`, `nidaqmx`, `PySide6-Essentials`, `sysidentpy==0.9.2`, and `pyncbt`. NI-DAQ hardware also requires the native NI-DAQmx driver.

> **SysIdentPy version pin:** PYDAQ 0.0.9 pins `sysidentpy==0.9.2` to keep the validated identification methods, basis functions, and `.syspy` serialization consistent. If another project requires a different SysIdentPy version, install PYDAQ in a separate virtual environment.

> **Linux (minimal / headless / WSL):** Standard desktop distributions usually include Qt system libraries already. On minimal Linux installations or WSL, if PySide6 fails to load the platform plugin, install:
> ```console
> sudo apt-get install -y libegl1 libgl1 libxkbcommon-x11-0 libxcb-cursor0
> ```

## Open the interface

Run the following command in the environment where you installed PYDAQ:

```console
pydaq
```

From Python, use the same environment and run:

```python
import pydaq

pydaq.gui()
```
