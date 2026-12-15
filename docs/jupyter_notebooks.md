---
title: Jupyter notebook examples
description: Browse PYDAQ notebook examples by experiment and hardware, plus offline PID, LQR, digital filtering and data-driven control exercises.
---
# Jupyter Notebooks

Explore examples grouped by purpose. Install PYDAQ in your notebook environment and choose the correct kernel. Hardware notebooks must be run on a configured device; review channel names, voltage limits and ports before execution.

## Notebook gallery

| Experiment | Arduino | NI-DAQ | Expected result |
| --- | --- | --- | --- |
| Data acquisition · beginner | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/arduino/example_get_data_arduino.ipynb) | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/nidaq/example_get_data_nidaq.ipynb) | Recorded input samples and plot |
| Signal generation · beginner | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/arduino/example_send_data_arduino.ipynb) | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/nidaq/example_send_data_nidaq.ipynb) | Selected output follows the configured signal |
| Step response · beginner | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/arduino/example_step_response_arduino.ipynb) | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/nidaq/example_step_response_nidaq.ipynb) | Input step and measured response |
| System identification · intermediate | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/arduino/example_get_model_arduino.ipynb) | [Notebook](https://github.com/samirmartins/pydaq/blob/main/examples/nidaq/example_get_model_nidaq.ipynb) | Estimated model and validation metrics |

[Launch the GUI notebook](https://github.com/samirmartins/pydaq/blob/main/examples/example_pydaq_gui.ipynb) (beginner; desktop environment, hardware only for physical experiments). Browse the [complete examples directory](https://github.com/samirmartins/pydaq/tree/main/examples).

## Offline control and filtering examples

Open the [offline control and filtering notebook](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_offline_control_and_filtering.ipynb) to run the four exercises together. These small exercises are designed for learning without opening a hardware connection. Run them independently in a notebook. The filter and LQR calculations illustrate the math used by the interface; the PID and fixed-structure examples use the PYDAQ classes directly.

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

1. Acquire measured input/output samples using a [step response](step_response_arduino.md) or an [NI-DAQ experiment](step_response_nidaq.md).
2. Identify a dynamic model with a suitable excitation signal, then validate predictions with held-out data ([Arduino](get_model_arduino.md) or [NI-DAQ](get_model_nidaq.md)).
3. Choose a controller design, validate it offline where possible, and only then evaluate a hardware experiment with appropriate limits.

For device setup see [Getting started](getting_started/quickstart.md).
