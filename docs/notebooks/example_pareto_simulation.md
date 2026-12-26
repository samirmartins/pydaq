---
title: "Multiobjective identification (AILS and MERR) (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: Multiobjective identification (AILS and MERR). Includes runnable Python code cells and output plots."
---

# Multiobjective identification (AILS and MERR)

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_pareto_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Balance dynamic free-run accuracy against steady-state operating points using PYDAQ multiobjective identification. The workflow is shown in two independent sections: **AILS** (parameter tuning on a fixed structure) and **MERR** (term structure selection).

## Setup: dynamic record and static operating-point curve

```python
import numpy as np
import matplotlib.pyplot as plt
from pydaq.system_identification import SystemIdentification
from pydaq.utils.identification import IdentificationRecord
from pydaq.utils.static_identification import StaticCurve
from pydaq.utils.offline_identification import offline_partition
from pydaq.utils.multiobjective_identification import evaluate_family, pareto_weights, score_selected_model

u = np.random.default_rng(23).uniform(0.7, 3.8, 180)
y = np.zeros_like(u)
for k in range(1, len(y)):
    y[k] = 0.25 * y[k - 1] + 0.40 * u[k - 1] + 0.002 * np.sin(k)

t = np.arange(len(u)) * 0.04
record = IdentificationRecord(u, y, t, 0, 108, len(t), (0.04, "simulation"), None)
parts = offline_partition(record, (60, 20, 20), lag=1)
curve = StaticCurve.from_polynomial([0.0, 0.51, 0.013], 0.7, 3.8, 16)
experiment = SystemIdentification(degree=1, inp_lag=1, out_lag=1, num_info_values=3, ext_lsq=False)
weights = pareto_weights(10)
```

## 1. AILS - coefficient tuning for a fixed structure

AILS keeps the regressor structure fixed and trades off dynamic SSE against static operating-point error across weight combinations. Pick the suggested compromise on validation, then evaluate once on the reserved test set.

```python
ails = evaluate_family(experiment, record, parts.training, parts.validation_score, curve, "ails", weights)
ails_best = ails.points[ails.suggestion]
ails_test_rrse, ails_pred = score_selected_model(record, parts.test_score, ails_best)
print(f"AILS validation: RRSE={ails_best.objectives[0]:.5f}, Static MAE={ails_best.objectives[1]:.5f} V | Test RRSE={ails_test_rrse:.5f}")

errors = np.array([pt.objectives for pt in ails.points])
front = errors[list(ails.front)]
test = parts.test_score

fig, (ax_p, ax_t) = plt.subplots(1, 2, figsize=(10, 3.8), constrained_layout=True)
ax_p.scatter(*errors.T, label="Candidates")
ax_p.scatter(*front.T, facecolors="none", edgecolors="tab:red", s=95, label="Pareto front")
ax_p.scatter(*ails_best.objectives, color="tab:green", s=70, label="Selected")
ax_p.set(title="AILS Pareto front (validation)", xlabel="Dynamic RRSE", ylabel="Static MAE (V)")
ax_p.legend()

ax_t.plot(t[test], y[test], label="Measured (test)")
ax_t.plot(t[test], ails_pred, "--", label="AILS free-run")
ax_t.set(title=f"AILS test fit (RRSE={ails_test_rrse:.4f})", xlabel="Time (s)", ylabel="Output (V)")
ax_t.legend()
plt.show()
```

![Output figure 1 from Pareto Simulation](../img/notebooks/example_pareto_simulation_01.png)

```text
AILS validation: RRSE=0.00482, Static MAE=0.02583 V | Test RRSE=0.00444
```

## 2. MERR - multiobjective term structure selection

MERR uses both dynamic and static information during term selection itself. Build the MERR Pareto front on validation and score the selected compromise on the reserved test set.

```python
merr = evaluate_family(experiment, record, parts.training, parts.validation_score, curve, "merr", weights)
merr_best = merr.points[merr.suggestion]
merr_test_rrse, merr_pred = score_selected_model(record, parts.test_score, merr_best)
print(f"MERR validation: RRSE={merr_best.objectives[0]:.5f}, Static MAE={merr_best.objectives[1]:.5f} V | Test RRSE={merr_test_rrse:.5f}")

errors = np.array([pt.objectives for pt in merr.points])
front = errors[list(merr.front)]

fig, (ax_p, ax_t) = plt.subplots(1, 2, figsize=(10, 3.8), constrained_layout=True)
ax_p.scatter(*errors.T, label="Candidates")
ax_p.scatter(*front.T, facecolors="none", edgecolors="tab:red", s=95, label="Pareto front")
ax_p.scatter(*merr_best.objectives, color="tab:green", s=70, label="Selected")
ax_p.set(title="MERR Pareto front (validation)", xlabel="Dynamic RRSE", ylabel="Static MAE (V)")
ax_p.legend()

ax_t.plot(t[test], y[test], label="Measured (test)")
ax_t.plot(t[test], merr_pred, "--", label="MERR free-run")
ax_t.set(title=f"MERR test fit (RRSE={merr_test_rrse:.4f})", xlabel="Time (s)", ylabel="Output (V)")
ax_t.legend()
plt.show()
```

![Output figure 2 from Pareto Simulation](../img/notebooks/example_pareto_simulation_02.png)

```text
MERR validation: RRSE=0.00449, Static MAE=0.02591 V | Test RRSE=0.00426
```
