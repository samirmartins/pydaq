---
title: Simulation without hardware
description: Explore PYDAQ PID, LQR and fixed-structure data-driven control using mathematical models and small offline experiments.
---
# Simulation without hardware

PYDAQ offers simulation options in its PID, LQR and data-driven control interfaces. The physical acquisition and output methods still require a device; simulations are not a replacement for validation on the real plant.

## Browser Digital Twin

To test complete acquisition, filtering, system identification, Pareto trade-off, PID, LQR and data-driven control workflows directly in the browser without installing Python or connecting hardware, open the [PYDAQ Digital Twin](/simulator/){ target="_blank" rel="noopener noreferrer" }. It includes virtual Arduino and NI-DAQ boards wired to four simulated plants: RC Network, DC Motor, Thermal Rig and Solenoid.

## Try a feedback controller

The following example exercises the public PID update method with a discrete first-order plant. It does not open a serial port or an NI-DAQ task.

```python
from pydaq.pid_control import PIDControl

pid = PIDControl(Kp=0.8, Ki=0.4, Kd=0, setpoint=1, period=0.1)
y = 0.0
response = []
for _ in range(100):
    u, error = pid.update(y)
    y = 0.9 * y + 0.1 * u
    response.append(y)

print(round(response[-1], 2))
```

Expected: the output approaches the unit reference (approximately 0.96 after 100 samples). This is an illustrative discrete plant, not measured hardware data.

## Identify a system in Jupyter

The [offline identification notebooks](../jupyter_notebooks.md#offline-system-identification-examples) generate their own input and output data. Start with the ARX example. The simulated plant has a pole at 0.8 and a DC gain of 1. Compare those values with the estimated transfer function, then reload the saved model and check its forecast.

## Explore additional controllers

- [PID Control](../pid_control_arduino.md): select **Simulation**, enter the plant transfer function and select the gains.
- [LQR Control](../lqr_control_arduino.md): select **Simulation**, supply discrete state-space matrices A, B, C, D and weights Q, R. Select a reference or regulator configuration.
- [Data-Driven Control](../data_driven_control_arduino.md): study fixed-structure controllers and NCbT; the interface supports a simulated plant. Validate controller behavior before relying on a hardware or closed-loop tuning workflow.
- [Offline examples](../jupyter_notebooks.md#offline-control-and-filtering-examples): compare filter and controller calculations without opening hardware.
