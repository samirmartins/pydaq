---
title: Jupyter notebook examples
description: Browse PYDAQ notebook examples by experiment and hardware, plus offline PID, LQR, digital filtering and data-driven control exercises.
---
# Jupyter Notebooks

Explore examples grouped by purpose. Install PYDAQ in your notebook environment and choose the correct kernel. Hardware notebooks must be run on a configured device; review channel names, voltage limits and ports before execution.

## Notebook gallery

### Hardware experiments (Arduino & NI-DAQ)

Most notebooks run on both boards: set `board` in their first code cell.

| Experiment | Level | Notebook | Expected result |
| --- | --- | --- | --- |
| Data acquisition | Beginner | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_data_acquisition.ipynb) | Samples of each channel, raw and filtered |
| Signal generation | Beginner | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_signal_generation.ipynb) | Waveform written to an output |
| Step response and Ziegler-Nichols gains | Beginner | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_step_response.ipynb) | Step response curve and Ziegler-Nichols gains |
| System identification | Intermediate | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_system_identification.ipynb) | NARX model and its validation |
| PID control | Intermediate | [Arduino](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_pid_control_arduino.ipynb) · [NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_pid_control_nidaq.ipynb) | Setpoint tracking with anti-windup |
| LQR control | Advanced | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_lqr_control.ipynb) | State held at a reference |
| Data-driven control | Advanced | [Arduino](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_data_driven_control_arduino.ipynb) · [NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_data_driven_control_nidaq.ipynb) | Controller tuned from data (`pyncbt`) |

Browse the [complete examples directory](https://github.com/samirmartins/pydaq/tree/main/examples).

## Offline control and filtering examples

These notebooks run **100% offline** with zero hardware required (and are automatically executed in PYDAQ's test suite):

| Simulation notebook | Level | Topics covered |
| --- | --- | --- |
| [PRBS & Signals](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_prbs_and_signals_simulation.ipynb) | Beginner / Intermediate | `Signal` PRBS generation, `var_tb`, and FFT bandwidth analysis |
| [Digital Filters (FIR vs. IIR)](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_digital_filters_simulation.ipynb) | Beginner / Intermediate | FIR (`firwin`) vs. Butterworth IIR (`butter`), `DiscreteFilter`, and frequency response |
| [PID Control Simulation](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_pid_control_simulation.ipynb) | Beginner / Intermediate | P vs. PI vs. PID on a second-order plant |
| [LQR Control Simulation](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_lqr_control_simulation.ipynb) | Intermediate | `Q`/`R` weighting tradeoffs and MIMO trajectory tracking via `trajectory_test.txt` |
| [Data-Driven Control (NCbT) Simulation](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_data_driven_control_simulation.ipynb) | Intermediate / Advanced | `tune_ncbt_open_loop()` and closed-loop check against the reference model |

For device setup see [Getting started](getting_started/quickstart.md).
