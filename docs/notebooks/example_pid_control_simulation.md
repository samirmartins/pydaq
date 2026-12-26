---
title: "PID control (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: PID control. Includes runnable Python code cells and output plots."
---

# PID control

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_pid_control_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Compares P, PI and PID on a second-order plant. Runs offline, without hardware.

`PIDControl.update(y)` returns the control action for the measurement `y`. The derivative acts on the measurement,
so a change of setpoint does not cause a spike:
$u(k) = K_p e(k) + K_i \sum_j e(j) T_s - K_d \frac{y(k) - y(k-1)}{T_s}$, with $e = r - y$.

```python
import numpy as np
import matplotlib.pyplot as plt
from pydaq.pid_control import PIDControl

ts = 0.1
t = np.arange(150) * ts

for label, (kp, ki, kd) in {"P": (1.5, 0.0, 0.0), "PI": (1.5, 0.9, 0.0), "PID": (1.8, 0.9, 0.6)}.items():
    pid = PIDControl(Kp=kp, Ki=ki, Kd=kd, setpoint=2.0, period=ts)
    y = y_prev = u_prev = 0.0
    output = []
    for _ in t:
        u = float(np.clip(pid.update(y)[0], 0.0, 5.0))  # boards output 0 to 5 V
        y, y_prev, u_prev = 1.55 * y - 0.60 * y_prev + 0.05 * u_prev, y, u  # plant with poles 0.8 and 0.75
        output.append(y)
    plt.plot(t, output, label=label)

plt.axhline(2.0, color="k", linestyle="--", label="setpoint")
plt.xlabel("Time [s]"); plt.ylabel("Output"); plt.legend()
plt.show()
```

![Output figure 1 from Pid Control Simulation](../img/notebooks/example_pid_control_simulation_01.png)

P alone leaves a steady error, the integral removes it and the derivative damps the response.
On a board, PYDAQ also stops the integral while the output is saturated (anti-windup).
To control in engineering units such as °C, pass `calibration_equation_uv="20*x + 10"` (volts to unit) and
`calibration_equation_vu="(x - 10)/20"` (unit to volts) to `PIDControl`.
