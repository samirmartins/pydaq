---
title: Jupyter notebook examples
description: Browse PYDAQ notebook examples directly in the documentation or open them on GitHub, covering hardware experiments and offline simulations.
---
# Jupyter Notebooks

Install PYDAQ and Matplotlib in your notebook environment and select that kernel in Jupyter. For hardware experiments, check the channel names, voltage limits and ports before running the first cell.

## Notebook gallery

### Hardware experiments (Arduino & NI-DAQ)

Most notebooks run on both boards: set `board` in their first code cell.

| Experiment | Level | Notebook | Expected result |
| --- | --- | --- | --- |
| Data acquisition | Beginner | [Read notebook](notebooks/example_data_acquisition.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_data_acquisition.ipynb) | Samples of each channel, raw and filtered |
| Signal generation | Beginner | [Read notebook](notebooks/example_signal_generation.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_signal_generation.ipynb) | Continuous PWM or analog waveform written to an output |
| Open-loop experiment (step & custom waveforms) | Beginner | [Read notebook](notebooks/example_open_loop_experiment.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_open_loop_experiment.ipynb) | Step response RC fit, Ziegler-Nichols gains, and custom chirp stimulus |
| System identification | Intermediate | [Read notebook](notebooks/example_system_identification.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_system_identification.ipynb) | Manual or automatic PRBS, model fit and validation |
| PID control | Intermediate | [Read notebook](notebooks/example_pid_control.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_pid_control.ipynb) | Setpoint tracking with anti-windup |
| LQR control | Advanced | [Read notebook](notebooks/example_lqr_control.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_lqr_control.ipynb) | State held at a reference |
| Data-driven control | Advanced | [Read notebook](notebooks/example_data_driven_control.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_data_driven_control.ipynb) | PRBS design and NCbT control |

Browse the [complete examples directory](https://github.com/samirmartins/pydaq/tree/main/examples).

## Offline system identification examples

Run these examples with PYDAQ 0.0.10 and SysIdentPy 0.9.2. Each notebook generates its own data. Start with the RC circuit to see how the excitation affects the frequencies you can observe.

| Simulation notebook | Level | Topics covered |
| --- | --- | --- |
| [Excitation design and comparison](notebooks/example_excitation_design_simulation.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_excitation_design_simulation.ipynb) | Intermediate | Design a PRBS from $\tau$ and compare PRBS, chirp, multisine, and APRBS waveforms and spectra. |
| [NARX model selection](notebooks/example_narx_simulation.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_narx_simulation.ipynb) | Intermediate | Compare linear ARX (`degree=1`) and nonlinear NARX (`degree=2`) lags, then reload a saved `.syspy` model. |
| [Advanced identification](notebooks/example_advanced_identification_simulation.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_advanced_identification_simulation.ipynb) | Advanced | Compare FROLS, AOLS, AIC, BIC, ridge regression and Fourier features on the same record. |
| [Multiobjective identification](notebooks/example_pareto_simulation.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_pareto_simulation.ipynb) | Advanced | Dedicated AILS and MERR sections: build Pareto fronts and score each winner on reserved test data. |

## Offline control and filtering examples

These notebooks run **100% offline** with zero hardware required (and are automatically executed in PYDAQ's test suite):

| Simulation notebook | Level | Topics covered |
| --- | --- | --- |
| [PRBS excitation](notebooks/example_prbs_simulation.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_prbs_simulation.ipynb) | Beginner / Intermediate | `Signal` PRBS generation, `var_tb`, and FFT bandwidth analysis |
| [Digital Filters (FIR vs. IIR)](notebooks/example_digital_filters_simulation.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_digital_filters_simulation.ipynb) | Beginner / Intermediate | FIR (`firwin`) vs. Butterworth IIR (`butter`), `DiscreteFilter`, and frequency response |
| [PID Control Simulation](notebooks/example_pid_control_simulation.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_pid_control_simulation.ipynb) | Beginner / Intermediate | P vs. PI vs. PID on a second-order plant |
| [LQR Control Simulation](notebooks/example_lqr_control_simulation.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_lqr_control_simulation.ipynb) | Intermediate | `Q`/`R` weighting tradeoffs and MIMO trajectory tracking via `trajectory_test.txt` |
| [Data-Driven Control (NCbT) Simulation](notebooks/example_data_driven_control_simulation.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_data_driven_control_simulation.ipynb) | Intermediate / Advanced | `tune_ncbt_open_loop()` and closed-loop check against the reference model |
| [OPC UA Industrial Simulation](notebooks/example_opcua_industrial_simulation.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_opcua_industrial_simulation.ipynb) | Intermediate | Built-in `OpcUaSimServer`, tag inspection, RTT benchmark, open-loop step, and bumpless PID with `SafeStopPolicy` |
| [Modbus TCP Industrial Simulation](notebooks/example_modbus_industrial_simulation.md) · [GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_modbus_industrial_simulation.ipynb) | Intermediate | Built-in `ModbusTcpSimServer`, `float32`/`uint16` register mapping, RTT benchmark, open-loop step, and PID control |

For device setup see [Getting started](getting_started/quickstart.md).
