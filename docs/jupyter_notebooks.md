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
| Data acquisition | Beginner | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_get_data.ipynb) | Samples of each channel, raw and filtered |
| Signal generation | Beginner | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_send_data.ipynb) | Waveform written to an output |
| Step response and Ziegler-Nichols gains | Beginner | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_step_response.ipynb) | Step response curve and Ziegler-Nichols gains |
| System identification | Intermediate | [Arduino or NI-DAQ](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_get_model.ipynb) | NARX model and its validation |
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
