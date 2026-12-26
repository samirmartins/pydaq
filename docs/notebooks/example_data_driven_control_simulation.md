---
title: "Data-Driven Control (NCbT) simulation (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: Data-Driven Control (NCbT) simulation. Includes runnable Python code cells and output plots."
---

# Data-Driven Control (NCbT) simulation

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_data_driven_control_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Tune a fixed-structure controller directly from open-loop PRBS data with Non-iterative Correlation-based Tuning (NCbT) and test closed-loop setpoint tracking offline.

## 1. Collect open-loop data and tune with NCbT

```python
import numpy as np
import matplotlib.pyplot as plt
from scipy import signal
from pydaq.data_driven_control import DataDrivenControl, create_default_ncbt_basis
from pydaq.utils.signals import Signal

ts, n = 0.05, 600
t = np.arange(n) * ts

# Unknown plant: y(k) = 0.75 y(k-1) + 0.25 u(k-1)
u = np.asarray(Signal(prbs_bits=7, prbs_seed=42, prbs_var_tb=2).prbs_final(cycles=n, ao_max=1.0, ao_min=-1.0), dtype=float)
y = signal.lfilter([0.0, 0.25], [1.0, -0.75], u) + 0.01 * np.random.default_rng(123).standard_normal(n)

# PYDAQ v0.0.9 default reference model (unit delay, unit DC gain)
num_M, den_M = [0.0, 0.2, 0.0], [1.0, -1.2, 0.4]
beta = create_default_ncbt_basis(order=4)

ddc = DataDrivenControl(period=ts)
rho = ddc.tune_ncbt_open_loop(u=u, y=y, num_M=num_M, den_M=den_M, Ts=ts, t=t, l=15, beta=beta)
print("Estimated rho =", np.round(rho, 4))
```

```text
Estimated rho = [ 0.8145 -0.3185 -0.0446 -0.1056]
```

## 2. Closed-loop tracking against the reference model

```python
t_cl = np.arange(140) * ts
r = np.where(t_cl < 0.5, 0.0, np.where(t_cl < 4.0, 1.0, 1.5))
y_cl, u_cl = np.zeros_like(r), np.zeros_like(r)

ddc.reset_controller()
for k in range(len(r)):
    if k:
        y_cl[k] = 0.75 * y_cl[k - 1] + 0.25 * u_cl[k - 1]
    ddc.setpoint = r[k]
    u_cl[k] = ddc.update(y_cl[k])[0]

fig, (ax_y, ax_u) = plt.subplots(2, 1, figsize=(8, 4.5), sharex=True, constrained_layout=True)
ax_y.step(t_cl, r, where="post", linestyle=":", color="gray", label="Setpoint r")
ax_y.plot(t_cl, signal.lfilter(num_M, den_M, r), "k--", label="Reference model M(q)r")
ax_y.plot(t_cl, y_cl, label="Closed-loop y")
ax_y.set_ylabel("Output"); ax_y.legend()

ax_u.step(t_cl, u_cl, where="post", label="Control u")
ax_u.set_xlabel("Time (s)"); ax_u.set_ylabel("Control u"); ax_u.legend()
plt.show()
```

![Output figure 1 from Data Driven Control Simulation](../img/notebooks/example_data_driven_control_simulation_01.png)
