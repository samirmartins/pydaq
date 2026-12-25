---
title: Jupyter notebook examples
description: Browse PYDAQ notebook examples by experiment and hardware, including offline excitation design, system identification, filtering and control.
---
# Jupyter Notebooks

Install PYDAQ and Matplotlib in your notebook environment and select that kernel in Jupyter. For hardware experiments, check the channel names, voltage limits and ports before running the first cell.

## Notebook gallery

### Hardware experiments (Arduino & NI-DAQ)

Most notebooks run on both boards: set `board` in their first code cell.

| Experiment | Level | Notebook | Expected result |
| --- | --- | --- | --- |
| Data acquisition | Beginner | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_data_acquisition.ipynb) | Samples of each channel, raw and filtered |
| Signal generation | Beginner | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_signal_generation.ipynb) | Continuous PWM or analog waveform written to an output |
| Open-loop experiment (step & custom waveforms) | Beginner | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_step_response.ipynb) | Step response RC fit, Ziegler-Nichols gains, and custom chirp stimulus |
| System identification | Intermediate | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_system_identification.ipynb) | Manual or automatic PRBS, model fit and validation |
| Live identification | Advanced | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_live_identification.ipynb) | Rolling model updates and free-run validation |
| PID control | Intermediate | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_pid_control.ipynb) | Setpoint tracking with anti-windup |
| LQR control | Advanced | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_lqr_control.ipynb) | State held at a reference |
| Data-driven control | Advanced | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_data_driven_control.ipynb) | PRBS design and NCbT control |

Browse the [complete examples directory](https://github.com/samirmartins/pydaq/tree/main/examples).

## Offline system identification examples

Run these examples with PYDAQ 0.0.9 and SysIdentPy 0.9.2. Each notebook generates its own data. Start with the RC circuit to see how the excitation affects the frequencies you can observe.

| Simulation notebook | Level | Topics covered |
| --- | --- | --- |
| [Excitation design](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_excitation_design_simulation.ipynb) | Intermediate | Design a PRBS for an RC circuit and compare its spectrum with a chirp. |
| [Excitation comparison](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_excitation_comparison_simulation.ipynb) | Intermediate | Compare seven signals, their spectra and the test errors of the fitted models. |
| [ARX model selection](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_arx_simulation.ipynb) | Intermediate | Compare lag limits, obtain H(z) and H(s), then reload a saved `.syspy` model and reproduce its forecast. |
| [Advanced identification](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_advanced_identification_simulation.ipynb) | Advanced | Compare FROLS, AOLS, AIC, BIC, ridge regression and Fourier features on the same record. |
| [Multiobjective identification](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_pareto_simulation.ipynb) | Advanced | Compare MERR and AILS Pareto fronts and score one model on reserved test data. |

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
