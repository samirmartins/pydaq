---
title: Quickstart - your first experiment
description: Launch PYDAQ on Windows, Linux or Python, run a PID simulation without hardware or record your first signal with Arduino, NI-DAQ, OPC UA or Modbus.
desktop_download: true
---
# Quickstart - your first experiment

## 1. Launch PYDAQ

Use the standalone desktop app without installing Python, or install the Python package.

[Install with pip](https://pypi.org/project/pydaq/){ #desktop-download .pydaq-button .primary } <span id="desktop-download-format" hidden></span>
{ .download-options .quickstart-download }

| Platform | Getting started |
| --- | --- |
| Windows (x86-64) | [Download](https://github.com/samirmartins/pydaq/releases/latest) and run the `.exe`. |
| Linux (x86-64) | [Download](https://github.com/samirmartins/pydaq/releases/latest) the `.AppImage`, make it executable and run it. |
| Python 3.10-3.14 | Run `pip install pydaq`, then type `pydaq` in your terminal. |

With the [Python package installed](https://pypi.org/project/pydaq/), you can also open the interface from Python.

```python
import pydaq

pydaq.gui()
```

## 2. Choose your experiment

| Experiment | What you can do | Guides |
| --- | --- | --- |
| Data Acquisition | Record, visualize and filter signals. | [Arduino](../data_acquisition_arduino.md) · [NI-DAQ](../data_acquisition_nidaq.md) |
| Signal Generation | Send built-in PWM/analog waveforms or a recorded file to an output. | [Arduino](../signal_generation_arduino.md) · [NI-DAQ](../signal_generation_nidaq.md) |
| Open-Loop Experiment | Run step, PRBS, chirp, or custom-file excitations and estimate RC/PID parameters. | [Arduino](../open_loop_experiment_arduino.md) · [NI-DAQ](../open_loop_experiment_nidaq.md) |
| System Identification | Fit and validate linear and nonlinear models. | [Arduino](../system_identification_arduino.md) · [NI-DAQ](../system_identification_nidaq.md) |
| PID Control | Tune a controller and track a setpoint. | [Arduino](../pid_control_arduino.md) · [NI-DAQ](../pid_control_nidaq.md) |
| LQR Control | Design an optimal state-feedback controller. | [Arduino](../lqr_control_arduino.md) · [NI-DAQ](../lqr_control_nidaq.md) |
| Data-Driven Control | Design a controller directly from experimental data. | [Arduino](../data_driven_control_arduino.md) · [NI-DAQ](../data_driven_control_nidaq.md) |
| Performance Benchmark | Measure sampling rates and timing variability. | [Both devices](../performance_benchmark.md) |

## 3. Run your first experiment

### Without hardware

1. Select **PID Control** → **Simulation**. Keep the default plant and proportional controller (Kp = 1).
2. Set the sample period to **0.05 s** and click **Start simulation**.
3. After about four seconds, change **Setpoint** from **5 V** to **3 V** and click **Apply changes**.

Watch the output settle near **2.5 V**. The remaining **0.5 V** is the steady-state error for this plant and proportional gain.

![PID simulation showing the output, tracking error and control action after a setpoint change from 5 V to 3 V](../img/quickstart_pid_simulation.png)

### With industrial simulators

Open **Tools > Industrial Simulators**, start OPC UA or Modbus TCP, and select **Use in Workbench**. The mapped input and output tags carry engineering units and safe-stop policies. Start with the read-only benchmark and data acquisition before running control. See [OPC UA / Fieldbus](opcua.md), [Modbus TCP/RTU](modbus.md) and [Industrial safety](../industrial_safety.md).

### With hardware

Configure your [Arduino](arduino.md) or [NI-DAQ](nidaq.md). In **Data Acquisition**, select the input channel, sample period and duration. Keep the signal within the device's voltage limits and click **Start acquisition**. Check the voltage trace and timing summary before using the data.

## 4. Explore further

[Design a PRBS from a step response](../automatic_prbs.md), try [other excitation signals](../excitation_signals.md), browse the [interface gallery](../interface_gallery.md), or explore [live identification, model comparison and export](../identification_models.md). The [Jupyter notebooks](../jupyter_notebooks.md) include offline examples of ARX modeling and multiobjective identification.
