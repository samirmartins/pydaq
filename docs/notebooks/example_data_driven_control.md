---
title: "Data-Driven Control (NCbT) (Hardware notebook)"
description: "PYDAQ hardware Jupyter notebook: Data-Driven Control (NCbT). Includes runnable Python code cells and output plots."
---

# Data-Driven Control (NCbT)

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_data_driven_control.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Run a fixed-structure NCbT controller on Arduino (`A0` / `D3`) or NI-DAQ (`ai0` / `ao0`) with an online setpoint step.

Guides: [Arduino](https://pydaq.org/data_driven_control_arduino/) · [NI-DAQ](https://pydaq.org/data_driven_control_nidaq/)

## 1. Configure the controller and open hardware

```python
from os import getenv
import time
import numpy as np
from pydaq.data_driven_control import DataDrivenControl, create_default_ncbt_basis

board = "arduino"  # or "nidaq"
ts = 0.05
duration = 6.0

# Optional: tune rho directly from a saved system_identification_* folder:
# u_exp = np.loadtxt(f"{data_dir}/input.dat"); y_exp = np.loadtxt(f"{data_dir}/output.dat")
# num_M, den_M = [0.0, 0.2, 0.0], [1.0, -1.2, 0.4]
# rho = ddc.tune_ncbt_open_loop(u=u_exp, y=y_exp, num_M=num_M, den_M=den_M, Ts=ts, l=20, beta=beta)

beta = create_default_ncbt_basis(order=4)
ddc = DataDrivenControl(rho=[0.31, 0.01, 0.0, 0.0], beta=beta, setpoint=2.5, period=ts)

if board == "arduino":
    ddc.com_port = getenv("PYDAQ_ARDUINO_PORT", "COM3")
    ddc.channels, ddc.ao_channels = ["A0"], ["D3"]
    if not ddc.data_driven_control_arduino():
        raise RuntimeError("Arduino not ready: check the port and PYDAQ firmware.")
else:
    ddc.device, ddc.terminal = "Dev1", "Diff"
    ddc.channels, ddc.ao_channels = ["ai0"], ["ao0"]
    ddc.data_driven_control_nidaq()
    if getattr(ddc, "task_ai", None) is None:
        raise RuntimeError("NI-DAQ not ready: check the NI-DAQmx driver and board.")
```

## 2. Run closed-loop control with a setpoint step (`2.5 V -> 3.5 V`)

```python
update = ddc.update_plot_arduino if board == "arduino" else ddc.update_plot_nidaq
t, y, r, u = [], [], [], []
start = time.perf_counter()
try:
    while (elapsed := time.perf_counter() - start) < duration:
        cycle_start = time.perf_counter()
        ddc.setpoint = 2.5 if elapsed < duration / 2 else 3.5
        feedback, _, setpoint, control = update()
        t.append(ddc.measurement_time); y.append(feedback); r.append(setpoint); u.append(control)
        board_clock = getattr(ddc.timing, "active", False) if board == "arduino" else ddc._io.hardware
        if not board_clock:
            time.sleep(max(0.0, ts - (time.perf_counter() - cycle_start)))
finally:
    if board == "arduino":
        ddc.ser.write(b"0\n")
        ddc.ser.close()
    else:
        try:
            ddc._io.pause()
            ddc.task_ao.write(0.0)
        finally:
            ddc.task_ao.close()
            ddc.task_ai.close()

print(f"Completed {len(t)} control cycles (final y = {y[-1]:.3f} V, setpoint = {r[-1]:.1f} V)")
```

```text
Completed 121 control cycles (final y = 3.475 V, setpoint = 3.5 V)
```

## 3. Plot tracking and control effort

```python
import matplotlib.pyplot as plt

fig, (top, bottom) = plt.subplots(2, 1, figsize=(8, 4.5), sharex=True, constrained_layout=True)
top.step(t, r, where="post", linestyle="--", color="k", label="Setpoint")
top.plot(t, y, label="Output y")
top.set_ylabel("Voltage (V)"); top.legend()

bottom.step(t, u, where="post", label="Control u")
bottom.set_xlabel("Time (s)"); bottom.set_ylabel("Control u (V)"); bottom.legend()
plt.show()
```

![Output figure 1 from Data Driven Control](../img/notebooks/example_data_driven_control_01.png)
