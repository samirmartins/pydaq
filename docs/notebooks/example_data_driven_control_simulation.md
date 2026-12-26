---
title: "Data-driven control (NCbT) (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: Data-driven control (NCbT). Includes runnable Python code cells and output plots."
---

# Data-driven control (NCbT)

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_data_driven_control_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

NCbT tunes the gains $\rho$ of a controller $C(q, \rho) = \rho^\top \beta(q)$ directly from input and output data,
so that the closed loop behaves like a chosen reference model $M(q)$. No model of the plant is needed. Runs offline, without hardware.

```python
import numpy as np
import matplotlib.pyplot as plt
from scipy import signal
from pydaq.data_driven_control import DataDrivenControl, create_default_ncbt_basis, create_default_reference_model
from pydaq.utils.signals import Signal

ts, n = 0.05, 600
t = np.arange(n) * ts

# Data from a plant that the method does not know: y(k) = 0.75 y(k-1) + 0.25 u(k-1)
u = np.asarray(Signal(prbs_bits=7, prbs_seed=42, prbs_var_tb=2).prbs_final(cycles=n, ao_max=1.0, ao_min=-1.0), dtype=float)
y = signal.lfilter([0.0, 0.25], [1.0, -0.75], u) + 0.01 * np.random.default_rng(123).standard_normal(n)

num_M, den_M = create_default_reference_model(Ts=ts, omega_bar=5.0, delay=2)  # desired closed loop
beta = create_default_ncbt_basis(order=4)                                      # integrator and FIR terms
ddc = DataDrivenControl(period=ts)
print("rho =", np.round(ddc.tune_ncbt_open_loop(u=u, y=y, num_M=num_M, den_M=den_M, Ts=ts, t=t, l=15, beta=beta), 4))
```

```text
rho = [ 0.0136  0.1453  0.0591 -0.1016]
```

Close the loop with the tuned controller and compare it with $M(q)$:

```python
r = np.where(np.arange(120) * ts >= 0.5, 1.0, 0.0)  # step at 0.5 s
y_cl, u_cl = np.zeros(len(r)), np.zeros(len(r))
ddc.reset_controller()
for k in range(len(r)):
    if k:
        y_cl[k] = 0.75 * y_cl[k - 1] + 0.25 * u_cl[k - 1]
    ddc.setpoint = r[k]
    u_cl[k] = ddc.update(y_cl[k])[0]

t_cl = np.arange(len(r)) * ts
plt.plot(t_cl, signal.lfilter(num_M, den_M, r), "k--", label="reference model M(q)")
plt.plot(t_cl, y_cl, label="closed loop")
plt.xlabel("Time [s]"); plt.legend()
plt.show()
```

![Output figure 1 from Data Driven Control Simulation](../img/notebooks/example_data_driven_control_simulation_01.png)

When the plant cannot run in open loop, record data with a controller already running and use
`tune_ncbt_closed_loop(u=..., y=..., r=..., ...)`, which also takes the reference `r` applied during the experiment.
On hardware, see `examples/hardware/example_data_driven_control.ipynb`.
