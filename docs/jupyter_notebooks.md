---
title: Jupyter notebook examples
description: Browse PYDAQ notebook examples by experiment and hardware, plus offline PID, LQR, digital filtering and data-driven control exercises.
---
# Jupyter Notebooks

Explore examples grouped by purpose. Install PYDAQ in your notebook environment and choose the correct kernel. Hardware notebooks must be run on a configured device; review channel names, voltage limits and ports before execution.

## Notebook gallery

### Hardware experiments (Arduino & NI-DAQ)

| Experiment | Level | Arduino | NI-DAQ | Expected result |
| --- | --- | --- | --- | --- |
| Data Acquisition | Beginner | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/arduino/example_get_data_arduino.ipynb) | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/nidaq/example_get_data_nidaq.ipynb) | Multi-channel input samples and plot |
| Digital filtering (FIR & IIR) | Intermediate | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/arduino/example_digital_filters_arduino.ipynb) | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/nidaq/example_digital_filters_nidaq.ipynb) | Real-time raw vs. filtered signal comparison |
| Signal Generation | Beginner | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/arduino/example_send_data_arduino.ipynb) | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/nidaq/example_send_data_nidaq.ipynb) | Single- or multi-channel output waveform |
| Step Response & PID tuning | Beginner | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/arduino/example_step_response_arduino.ipynb) | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/nidaq/example_step_response_nidaq.ipynb) | Step response curve and Ziegler-Nichols gains |
| System Identification (`SysIdentPy`) | Intermediate | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/arduino/example_get_model_arduino.ipynb) | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/nidaq/example_get_model_nidaq.ipynb) | Estimated NARX/ARX model and validation metrics |
| PID Control | Intermediate | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/arduino/example_pid_control_arduino.ipynb) | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/nidaq/example_pid_control_nidaq.ipynb) | Closed-loop setpoint tracking with anti-windup |
| LQR Control | Advanced | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/arduino/example_lqr_control_arduino.ipynb) | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/nidaq/example_lqr_control_nidaq.ipynb) | State-space regulation or trajectory tracking |
| Data-Driven Control (NCbT) | Advanced | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/arduino/example_data_driven_control_arduino.ipynb) | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/nidaq/example_data_driven_control_nidaq.ipynb) | Data-tuned closed-loop controller (`pyncbt`) |

[Launch the GUI notebook](https://github.com/samirmartins/pydaq/blob/main/examples/example_pydaq_gui.ipynb) (beginner; desktop environment, includes built-in firmware upload and sampling benchmarking). Browse the [complete examples directory](https://github.com/samirmartins/pydaq/tree/main/examples).

## Offline control and filtering examples

These notebooks run **100% offline** with zero hardware required (and are automatically executed in PYDAQ's test suite):

| Simulation notebook | Level | Topics covered |
| --- | --- | --- |
| [Quick Tour: Offline Control & Filtering](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_offline_control_and_filtering.ipynb) | Beginner | Compact 4-in-1 tour: `PIDControl`, `DiscreteFilter`, `LQRControl`, and `DataDrivenController` |
| [PRBS & Signals](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_prbs_and_signals_simulation.ipynb) | Beginner / Intermediate | `Signal` PRBS generation, `var_tb`, and FFT bandwidth analysis |
| [Digital Filters (FIR vs. IIR)](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_digital_filters_simulation.ipynb) | Beginner / Intermediate | FIR (`firwin`) vs. Butterworth IIR (`butter`), `DiscreteFilter`, and frequency response |
| [PID Control Simulation](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_pid_control_simulation.ipynb) | Beginner / Intermediate | P vs. PI vs. PID, 0–5 V anti-windup clamping, and sensor calibration equations |
| [LQR Control Simulation](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_lqr_control_simulation.ipynb) | Intermediate | `Q`/`R` weighting tradeoffs and MIMO trajectory tracking via `trajectory_test.txt` |
| [Data-Driven Control (NCbT) Simulation](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_data_driven_control_simulation.ipynb) | Intermediate / Advanced | End-to-end `tune_ncbt_open_loop()`, equivalent $C(q)$, and reference-model validation |

### Digital filtering

```python
import numpy as np
from scipy.signal import lfilter

x = np.array([1., -1., 1., -1., 1.])
y = lfilter([0.5, 0.5], [1.0], x)
print(y)
```

Expected: `[0.5, 0, 0, 0, 0]` (initial transient followed by suppression of the alternating signal). Use the [Arduino](digital_filters_arduino.md) or [NI-DAQ](digital_filters_nidaq.md) filter tab for physical measurements.

### PID

Follow the [first-order plant example](getting_started/simulation.md#try-a-feedback-controller). Increase or decrease the proportional and integral gains and observe the transient and steady-state error. Related hardware guides: [Arduino](pid_control_arduino.md) and [NI-DAQ](pid_control_nidaq.md).

### LQR

```python
import numpy as np
from scipy.linalg import solve_discrete_are

A, B = np.array([[1.0]]), np.array([[1.0]])
Q, R = np.eye(1), np.eye(1)
P = solve_discrete_are(A, B, Q, R)
K = np.linalg.solve(R + B.T @ P @ B, B.T @ P @ A)
x = np.array([1.0])
for _ in range(6):
    x = A @ x - B @ K @ x
print(x)
```

Expected: the scalar state decays toward zero (approximately 0.0031 after six updates). Repeat the setup in the PYDAQ LQR interface using discrete-time matrices with the correct sample period. [Arduino](lqr_control_arduino.md) · [NI-DAQ](lqr_control_nidaq.md).

### Fixed-structure data-driven controller

```python
from pydaq.data_driven_control import DataDrivenController

controller = DataDrivenController(rho=[0.5], beta=[([1.0], [1.0])])
print(controller.update(2.0))
```

Expected: `1.0`. This demonstrates a controller sample with known coefficients; it is not an NCbT tuning experiment. See the [Arduino](data_driven_control_arduino.md) and [NI-DAQ](data_driven_control_nidaq.md) guides for PRBS data collection and controller tuning.

## Integrated workflow

1. Acquire measured input/output samples using a [Step Response](step_response_arduino.md) or an [NI-DAQ experiment](step_response_nidaq.md).
2. Identify a dynamic model with a suitable excitation signal, then validate predictions with held-out data ([Arduino](get_model_arduino.md) or [NI-DAQ](get_model_nidaq.md)).
3. Choose a controller design, validate it offline where possible, and only then evaluate a hardware experiment with appropriate limits.

For device setup see [Getting started](getting_started/quickstart.md).
