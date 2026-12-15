---
title: Quickstart — your first experiment
description: Launch the PYDAQ interface, choose Arduino, NI-DAQ or simulation, and follow a short path to an observable result.
---
# Quickstart — your first experiment

## 1. Install and launch

Follow [Installation and compatibility](installation.md), then run:

```python
from pydaq.pydaq_global import PydaqGui

PydaqGui()
```

The desktop window presents Arduino and NI-DAQ workflows. Select the hardware family or explore a simulation in a supported controller tab.

## 2. Choose your experiment

| If you have… | Start here | Expected result |
| --- | --- | --- |
| An Arduino | [Configure Arduino](arduino.md) → [Get Data](../get_data_arduino.md) | Voltage samples plotted against time |
| An NI-DAQ device | [Configure NI-DAQ](nidaq.md) → [Get Data](../get_data_nidaq.md) | Samples from selected analog input channels |
| No board | [Simulation](simulation.md) | Feedback controller response on a mathematical plant |

## 3. Record and inspect data

For acquisition, select the input channels, sample period and duration. Choose real-time or end-of-session plotting, and an output directory if saving data. Use a safe input voltage within your specific device's limits. Check the channel units and time axis before using the recorded data for identification.

![Recorded Arduino voltage measurements](../img/acquired_data_arduino.png)

## 4. Continue the workflow

Explore the [notebook gallery](../jupyter_notebooks.md), [system identification](../get_model_arduino.md), [PID](../pid_control_arduino.md) or [sampling benchmark](../benchmarking.md). See the [error dictionary](../error_dictionary.md) if the interface reports a configuration or communication problem.
