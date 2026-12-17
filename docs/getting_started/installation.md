---
title: Installation and compatibility
description: Install PYDAQ with pip, check Python and hardware requirements, and choose a supported workflow for your first experiment.
---
# Installation and compatibility

PYDAQ is a Python package with a desktop graphical interface and Python classes for acquisition, identification and control.

## Install in a virtual environment

PYDAQ 0.0.8 requires **Python 3.10 or newer**. PYDAQ is tested in CI on Python 3.10 and 3.13 across Linux and Windows; individual dependencies may impose additional requirements.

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

The package uses `numpy`, `scipy`, `pyqtgraph`, `pyserial`, `nidaqmx`, `PySide6-Essentials`, `sysidentpy`, and `pyncbt`. Matplotlib is included in the optional test dependencies. NI-DAQ hardware also requires the native NI-DAQmx driver.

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

Both options require a graphical desktop. If your terminal cannot find `pydaq`, activate the environment and check `python -m pip show pydaq`.

In Spyder or Jupyter, see [how the launch function handles Qt sessions](../reference/index.md#desktop-interface).

See the [quickstart](quickstart.md), [Arduino setup](arduino.md), [NI-DAQ setup](nidaq.md) or [offline simulation](simulation.md).
