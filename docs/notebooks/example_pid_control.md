---
title: "PID control (Hardware notebook)"
description: "PYDAQ hardware Jupyter notebook: PID control. Includes runnable Python code cells and output plots."
---

# PID control

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_pid_control.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Holds the input at `setpoint` with a discrete PID, then sets the output back to 0 V.
The notebook runs the loop itself: each call to `update_plot_...()` reads the input, computes the control action and writes it.

In Arduino mode, connect D3 through a 2 kΩ resistor to A0 and connect a 22 µF capacitor from A0 to Arduino GND.
The example uses PI control to bring the capacitor voltage to 2.5 V. The design assumes
a first-order RC with unity DC gain and chooses a target closed-loop time constant equal
to the nominal open-loop value of 44 ms. With this choice, $K_p = 1$ and $K_i = 1/(RC)$.
The loop runs every 10 ms for 2 s. In NI-DAQ mode it runs every 0.2 s for 20 s.

Set `board` to `"arduino"` or `"nidaq"`. Arduino needs the PYDAQ firmware (**Tools → Hardware Setup** in `pydaq.gui()`) and its serial port (`COM3`, `/dev/ttyACM0`). NI-DAQ needs the NI-DAQmx driver and the device name shown in NI MAX (`Dev1`).

Set `PYDAQ_ARDUINO_PORT` or edit the port in the first code cell to match your Arduino.

Guides: [Arduino](https://pydaq.org/pid_control_arduino/) · [NI-DAQ](https://pydaq.org/pid_control_nidaq/)

```python
from os import getenv
import time

from pydaq.pid_control import PIDControl

board = "arduino"  # or "nidaq"

if board == "arduino":
    ts, duration = 0.01, 2.0
    rc = 2_000 * 22e-6
    pid = PIDControl(Kp=1.0, Ki=1.0 / rc, Kd=0.0, setpoint=2.5, period=ts)
    pid.com_port = getenv("PYDAQ_ARDUINO_PORT", "COM3")
    pid.channels, pid.ao_channels = ["A0"], ["D3"]
    if not pid.pid_control_arduino():
        raise RuntimeError("Arduino not ready: check the port and the PYDAQ firmware.")
else:
    ts, duration = 0.2, 20.0
    pid = PIDControl(Kp=1.5, Ki=0.6, Kd=0.05, setpoint=2.5, period=ts)  # gains from example_open_loop_experiment.ipynb
    pid.device, pid.terminal = "Dev1", "Diff"
    pid.channels, pid.ao_channels = ["ai0"], ["ao0"]
    if not pid.pid_control_nidaq():
        raise RuntimeError("NI-DAQ not ready: check the NI-DAQmx driver and the board.")
```

```python
update = pid.update_plot_arduino if board == "arduino" else pid.update_plot_nidaq
t, y, r, u = [], [], [], []
start = time.perf_counter()
try:
    while time.perf_counter() - start < duration:
        cycle_start = time.perf_counter()
        feedback, _, setpoint, control = update()
        t.append(pid.measurement_time); y.append(feedback); r.append(setpoint); u.append(control)
        board_clock = getattr(pid.timing, "active", False) if board == "arduino" else pid._io.hardware
        if not board_clock:  # without a board clock, the notebook keeps the pace
            time.sleep(max(0.0, ts - (time.perf_counter() - cycle_start)))
finally:
    if board == "arduino":
        pid.ser.write(b"0\n")  # output back to 0 V
        pid.ser.close()
    else:
        try:
            pid._io.pause()
            pid.task_ao.write(0.0)  # output back to 0 V
        finally:
            pid.task_ao.close()
            pid.task_ai.close()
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

![Output figure 1 from Pid Control](../img/notebooks/example_pid_control_01.png)
