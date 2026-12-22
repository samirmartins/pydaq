---
title: Quickstart — your first experiment
description: Launch the PYDAQ interface, choose Arduino, NI-DAQ or simulation, and follow a short path to an observable result.
---
# Quickstart — your first experiment

## 1. Install and launch

Follow [Installation and compatibility](installation.md), then run `pydaq` in your terminal. From Python, use the following instead:

```python
import pydaq

pydaq.gui()
```

The window opens on **Data Acquisition**. Pick the device family and device at the top and an experiment or controller in the left rail. Controllers also run in **Simulation** without a board.

## 2. Choose your experiment

| If you have… | Start here | Expected result |
| --- | --- | --- |
| An Arduino | [Configure Arduino](arduino.md) → [Data Acquisition](../get_data_arduino.md) | Voltage samples plotted against time |
| An NI-DAQ device | [Configure NI-DAQ](nidaq.md) → [Data Acquisition](../get_data_nidaq.md) | Samples from selected analog input channels |
| No board | [Simulation](simulation.md) | Feedback controller response on a mathematical plant |
| No board, with Jupyter | [Offline system identification](../jupyter_notebooks.md#offline-system-identification-examples) | A validated ARX model or a Pareto front |

## 3. Record and inspect data

For acquisition, select the input channels, sample period and duration. Choose real-time or end-of-session plotting, and an output directory if saving data. Use a safe input voltage within your specific device's limits. Check the channel units and time axis before using the recorded data for identification.

When a session ends, a notice shows where the data was saved, whether the board kept time (dropped frames, late outputs, host overruns or an incomplete session are listed; otherwise **Valid**) and, after a step response, the Ziegler–Nichols gains of each channel. `timing.json` in the saved folder holds the details.

![Recorded Arduino voltage measurements](../img/acquired_data_arduino.png)

## 4. Continue the workflow

Explore the [notebook gallery](../jupyter_notebooks.md), [System Identification](../get_model_arduino.md), [PID Control](../pid_control_arduino.md) or [Performance Benchmark](../benchmarking.md). See the [error dictionary](../error_dictionary.md) if the interface reports a configuration or communication problem.
