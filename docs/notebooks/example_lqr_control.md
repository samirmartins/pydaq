---
title: "LQR control (Hardware notebook)"
description: "PYDAQ hardware Jupyter notebook: LQR control. Includes runnable Python code cells and output plots."
---

# LQR control

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_lqr_control.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Regulates the plant with the gain `K` that minimizes the cost set by `Q` and `R` for the discrete model
$x_{k+1} = A x_k + B u_k$. Here the state is the voltage read at the input.

Connect D9 through a 2 kΩ resistor to A0 and connect a 22 µF capacitor from A0 to Arduino GND.
For Arduino, the state is the capacitor voltage. With unity DC gain and a zero-order hold on the average PWM voltage, $A = e^{-T_s/(RC)}$, $B = 1 - A$ and the 2.5 V reference has a 2.5 V equilibrium input.

Set `board` to `"arduino"` or `"nidaq"`. Arduino needs the PYDAQ firmware (**Tools → Hardware Setup** in `pydaq.gui()`) and its serial port (`COM3`, `/dev/ttyACM0`). NI-DAQ needs the NI-DAQmx driver and the device name shown in NI MAX (`Dev1`).

Set `PYDAQ_ARDUINO_PORT` or edit the port in the first code cell to match your Arduino.

Guides: [Arduino](https://pydaq.org/lqr_control_arduino/) · [NI-DAQ](https://pydaq.org/lqr_control_nidaq/)

```python
from os import getenv

import numpy as np
from pydaq.lqr_control import LQRControl

board = "arduino"  # or "nidaq"
port = getenv("PYDAQ_ARDUINO_PORT", "COM3")

if board == "arduino":
    ts = 0.01
    rc = 2_000 * 22e-6
    a = np.exp(-ts / rc)
    lqr = LQRControl(com=port, ai_channel="A0", ao_channel="D9", ts=ts,
                     session_duration=2.0, plot_mode="end")
    lqr.A, lqr.B = np.array([[a]]), np.array([[1.0 - a]])
    lqr.Q = np.array([[1.0]])
    lqr.plot_prefs = {"y": False, "x": True, "e": True, "u": True}
else:
    lqr = LQRControl(device="Dev1", ai_channel="ai0", ao_channel="ao0", terminal="Diff", ts=0.2,
                     session_duration=15.0, plot_mode="end")
    lqr.A, lqr.B = np.array([[0.85]]), np.array([[0.15]])
    lqr.Q = np.array([[10.0]])

lqr.C, lqr.D = np.array([[1.0]]), np.array([[0.0]])
lqr.R = np.array([[1.0]])
lqr.use_reference = True
lqr.x_ref = np.array([[2.5]])
lqr.u_eq = np.array([[2.5]])

if board == "arduino":
    lqr.lqr_control_arduino()
else:
    lqr.lqr_control_nidaq()

print(f"A = {lqr.A.item():.4f}, B = {lqr.B.item():.4f}, K = {lqr.K.item():.4f}")
```

![Output figure 1 from Lqr Control](../img/notebooks/example_lqr_control_01.png)

```text

[PYDAQ] LQR Gain K calculated: [[0.34965093]]

[PYDAQ] Running LQR Control ...

[PYDAQ] Thread finished. Total time: 2.01774s | Cycles: 201 | Avg: 0.01004s

[PYDAQ] Saving data ...

[PYDAQ] Data saved ...
A = 0.7967, B = 0.2033, K = 0.3497
```
