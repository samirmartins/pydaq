---
title: "Data-driven control (Hardware notebook)"
description: "PYDAQ hardware Jupyter notebook: Data-driven control. Includes runnable Python code cells and output plots."
---

# Data-driven control

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_data_driven_control.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Runs a controller $C(q, \rho) = \rho^\top \beta(q)$ for 20 s, then sets the output back to 0 V.
The gains $\rho$ can be tuned from recorded open-loop data with NCbT, without a model of the plant.
The notebook runs the loop itself: each call to `update_plot_...()` reads the input, computes the control action, and writes it. Recordings saved from the desktop interface are stored in timestamped `data_driven_control_YYYY-MM-DD_HH-MM-SS/` folders with `time.dat` and `timing.json`.

Set `board` to `"arduino"` or `"nidaq"`. Arduino needs the PYDAQ firmware (**Tools → Hardware Setup** in `pydaq.gui()`) and its serial port (`COM3`, `/dev/ttyACM0`, `/dev/ttyUSB0`). NI-DAQ needs the NI-DAQmx driver and the device name shown in NI MAX (`Dev1`).

Set `PYDAQ_ARDUINO_PORT` or edit the port in the first code cell to match your Arduino.

Guides: [Arduino](https://pydaq.org/data_driven_control_arduino/) · [NI-DAQ](https://pydaq.org/data_driven_control_nidaq/)

## 1. Select the board and controller basis

```python
from os import getenv
import time
import numpy as np
from pydaq.data_driven_control import DataDrivenControl, create_default_ncbt_basis, create_default_reference_model

board = "arduino"  # or "nidaq"

ts = 0.1 if board == "arduino" else 0.05  # sample period [s]
duration = 20.0
beta = create_default_ncbt_basis(order=4)
ddc = DataDrivenControl(rho=[0.75, -0.6, 0.0, 0.0], beta=beta, setpoint=2.5, period=ts)
```

## 2. Design a PRBS for the RC circuit

This cell only plans the open-loop experiment. For 2 kΩ and 22 µF, the nominal time constant is 44 ms. A first-order response settles to within 5% in about three time constants. Use the same automatic design rule as **PRBS collection** in the desktop interface.

The RC requires faster sampling than the original 20 s control example. For a new RC run, use 10 ms throughout collection, tuning and control. Enter the printed settings in **Data-Driven Control → PRBS collection → Auto-design PRBS** with the actual time constant and settling time. Inspect the proposed settings and voltage limits before starting. A sufficient sample count alone cannot guarantee a full-rank regression.

```python
from pydaq.utils.excitation import instrument_minimum
from pydaq.utils.prbs_design import design_prbs

tau = 2000 * 22e-6
settling = -tau * np.log(0.05)
collection_ts = 0.01
instrument_length = 15
minimum = max(20, instrument_minimum(instrument_length, len(beta)))
plan = design_prbs(tau, settling, collection_ts, max_duration=8, min_period_samples=minimum)
print(f"Ts = {collection_ts:g} s, tau = {tau:g} s, settling = {settling:.3f} s")
print(f"{plan.bits} bits, {plan.samples_per_bit} samples/bit, {plan.samples} samples in {plan.duration:g} s")
assert plan.samples >= minimum
```

```text
Ts = 0.01 s, tau = 0.044 s, settling = 0.132 s
6 bits, 1 samples/bit, 63 samples in 0.63 s
```

## 3. Run the controller

The saved example uses the original gains and sample period. The design above does not change them or drive the output. To tune from a saved System Identification recording instead, set `ts` in the first cell to the recording period and rerun it before pointing `data_dir` to the timestamped `system_identification_YYYY-MM-DD_HH-MM-SS/` folder. Use only data from the selected board. Check the reference model and gains before closing the loop.

```python
# To tune rho for your plant, point data_dir to a timestamped system_identification_* folder saved at this ts
data_dir = None
if data_dir is not None:
    u_exp = np.loadtxt(f"{data_dir}/input.dat")
    y_exp = np.loadtxt(f"{data_dir}/output.dat")
    if board == "arduino":  # on Arduino the output file is one sample ahead
        u_exp, y_exp = u_exp[1:], y_exp[:-1]
    num_M, den_M = [0.0, 0.2, 0.0], [1.0, -1.2, 0.4]  # unit-delay, unit-DC-gain reference model
    print("rho =", ddc.tune_ncbt_open_loop(u=u_exp, y=y_exp, num_M=num_M, den_M=den_M, Ts=ts, l=instrument_length, beta=beta))

if board == "arduino":
    ddc.com_port = getenv("PYDAQ_ARDUINO_PORT", "COM3")
    ddc.channels, ddc.ao_channels = ["A0"], ["D3"]  # input and PWM output
    if not ddc.data_driven_control_arduino():
        raise RuntimeError("Arduino not ready: check the port and the PYDAQ firmware.")
else:
    ddc.device, ddc.terminal = "Dev1", "Diff"
    ddc.channels, ddc.ao_channels = ["ai0"], ["ao0"]
    ddc.data_driven_control_nidaq()
    if getattr(ddc, "task_ai", None) is None:
        raise RuntimeError("NI-DAQ not ready: check the NI-DAQmx driver and the board.")
```

```python
update = ddc.update_plot_arduino if board == "arduino" else ddc.update_plot_nidaq
t, y, r, u = [], [], [], []
start = time.perf_counter()
try:
    while time.perf_counter() - start < duration:
        cycle_start = time.perf_counter()
        feedback, _, setpoint, control = update()
        t.append(ddc.measurement_time); y.append(feedback); r.append(setpoint); u.append(control)
        board_clock = getattr(ddc.timing, "active", False) if board == "arduino" else ddc._io.hardware
        if not board_clock:  # without a board clock, the notebook keeps the pace
            time.sleep(max(0.0, ts - (time.perf_counter() - cycle_start)))
finally:
    if board == "arduino":
        ddc.ser.write(b"0\n")  # output back to 0 V
        ddc.ser.close()
    else:
        try:
            ddc._io.pause()
            ddc.task_ao.write(0.0)  # output back to 0 V
        finally:
            ddc.task_ao.close()
            ddc.task_ai.close()
```

```python
import matplotlib.pyplot as plt

fig, (top, bottom) = plt.subplots(2, 1, sharex=True)
top.plot(t, y, label="output")
top.plot(t, r, "k--", label="setpoint")
top.legend()
bottom.step(t, u, where="post")
bottom.set_xlabel("Time [s]")
bottom.set_ylabel("Control action [V]")
plt.show()
```

![Output figure 1 from Data Driven Control](../img/notebooks/example_data_driven_control_01.png)
