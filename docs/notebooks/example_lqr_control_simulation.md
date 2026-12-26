---
title: "LQR control (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: LQR control. Includes runnable Python code cells and output plots."
---

# LQR control

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_lqr_control_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

For the model $x_{k+1} = A x_k + B u_k$, LQR finds the gain $K$ of $u = -K(x - x_{ref}) + u_{eq}$ that minimizes
$\sum (x - x_{ref})^\top Q (x - x_{ref}) + (u - u_{eq})^\top R (u - u_{eq})$. Runs offline, without hardware.
`simulate_lqr()` computes $K$, simulates the loop and plots it.

```python
import numpy as np
from pydaq.lqr_control import LQRControl

ts = 0.1
lqr = LQRControl(ts=ts, session_duration=6.0, save=False)
lqr.A = np.array([[1.0, ts], [0.0, 0.92]])  # states: position and velocity
lqr.B = np.array([[0.5 * ts**2], [ts]])
lqr.use_reference = True
lqr.x_ref = np.array([[1.0, 0.0]])  # reach position 1 and stop
lqr.u_eq = np.array([[0.0]])        # no input is needed to stay there
lqr.plot_prefs = {"y": False, "x": True, "e": False, "u": True}

for Q, R in [(np.diag([50.0, 1.0]), np.array([[0.1]])), (np.diag([1.0, 1.0]), np.array([[10.0]]))]:
    lqr.Q, lqr.R = Q, R
    lqr.simulate_lqr()
```

![Output figure 1 from Lqr Control Simulation](../img/notebooks/example_lqr_control_simulation_01.png)

![Output figure 2 from Lqr Control Simulation](../img/notebooks/example_lqr_control_simulation_02.png)

```text

[PYDAQ] LQR Gain K calculated: [[15.86563994  5.42512359]]

[PYDAQ] Running LQR Control Simulation ...

[PYDAQ] LQR Gain K calculated: [[0.31017491 0.36556967]]

[PYDAQ] Running LQR Control Simulation ...
```

A larger `Q` brings the state to the reference faster; a larger `R` spends less control action.

## Follow a trajectory

With one row of `x_ref` per sample, the reference changes over time. `u_eq` must then hold each reference:
$(I - A) x_{ref} = B u_{eq}$.

```python
traj = np.loadtxt("../data/trajectory_test.txt")[::30]  # two states, one row per sample

track = LQRControl(ts=0.1, session_duration=9.9, save=False)
track.A = np.array([[0.85, 0.05], [0.0, 0.80]])
track.B = np.array([[0.25, 0.0], [0.0, 0.30]])
track.Q, track.R = np.diag([25.0, 25.0]), np.diag([0.5, 0.5])
track.use_reference = True
track.x_ref = traj
track.u_eq = np.linalg.solve(track.B, (np.eye(2) - track.A) @ traj.T).T
track.plot_prefs = {"y": False, "x": True, "e": False, "u": True}
track.simulate_lqr()
```

![Output figure 3 from Lqr Control Simulation](../img/notebooks/example_lqr_control_simulation_03.png)

```text

[PYDAQ] LQR Gain K calculated: [[2.67555938 0.16125602]
 [0.00493448 2.22520657]]

[PYDAQ] Running LQR Control Simulation ...
```
