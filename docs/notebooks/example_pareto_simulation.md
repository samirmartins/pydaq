---
title: "Balance dynamic and static accuracy (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: Balance dynamic and static accuracy. Includes runnable Python code cells and output plots."
---

# Balance dynamic and static accuracy

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_pareto_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Compare MERR and AILS on the same simulated experiment with PYDAQ 0.0.9 and SysIdentPy 0.9.2. Choose a model before inspecting the reserved test interval.

## 1. Define two sources of information

The simulated dynamics imply a static slope of $0.4/(1-0.25)$. Use a slightly curved theoretical reference to create a trade-off for a linear model. The 16 static points cover the full input range.

```python
import numpy as np
import matplotlib.pyplot as plt
from pydaq.get_model import GetModel
from pydaq.utils.identification import IdentificationRecord
from pydaq.utils.static_identification import StaticCurve
from pydaq.utils.offline_identification import offline_partition

u = np.random.default_rng(23).uniform(0.7, 3.8, 180)
y = np.zeros_like(u)
for k in range(1, len(y)):
    y[k] = 0.25 * y[k-1] + 0.4 * u[k-1] + 0.002 * np.sin(k)
t = np.arange(len(u)) * 0.04
record = IdentificationRecord(u, y, t, 0, 108, len(t), (0.04, "simulation"), None)
parts = offline_partition(record, (60, 20, 20), lag=1)
curve = StaticCurve.from_polynomial([0, 0.51, 0.013], 0.7, 3.8, 16)
experiment = GetModel(degree=1, inp_lag=1, out_lag=1, num_info_values=3, ext_lsq=False)
```

## 2. Build the two fronts

MERR selects terms using dynamic and static information. PYDAQ pairs interpolated static training values with the dynamic training rows. AILS adjusts coefficients for a fixed structure. Both methods reserve static points for validation. Several weights can produce the same model.

```python
from pydaq.utils.multiobjective_identification import evaluate_family, pareto_weights

families = {}
fig, axes = plt.subplots(1, 2, figsize=(10, 4), constrained_layout=True)
for ax, method in zip(axes, ["merr", "ails"]):
    family = evaluate_family(experiment, record, parts.training, parts.validation_score,
                             curve, method, pareto_weights(10))
    families[method] = family
    for weights, reason in family.rejected:
        print(method.upper(), weights, reason)
    errors = np.array([point.objectives for point in family.points])
    front = errors[list(family.front)]
    ax.scatter(*errors.T, label="Candidates")
    ax.scatter(*front.T, facecolors="none", edgecolors="tab:red", s=95, label="Front")
    ax.set(title=method.upper(), xlabel="Dynamic RRSE", ylabel="Static RMSE (V)")
    ax.legend()
plt.show()
```

![Output figure 1 from Pareto Simulation](../img/notebooks/example_pareto_simulation_01.png)

```text
AILS (np.float64(0.0), np.float64(1.0)) No stable equilibrium continues the selected branch at 0.7 V. inconclusive · A multiplier lies in the unit-circle tolerance band.
```

## 3. Confirm one model

The lower left of each plot is preferable. Use the suggested compromise from AILS for this exercise. Once the test score is visible, changing the model would turn the test into another validation step.

```python
from pydaq.utils.multiobjective_identification import score_selected_model

family = families["ails"]
selected = family.points[family.suggestion]
print("Validation RRSE and static RMSE (V)", selected.objectives)
score, prediction = score_selected_model(record, parts.test_score, selected)
print("Test RRSE", score)
assert np.isfinite(score)
test = parts.test_score
plt.plot(t[test], y[test], label="Simulated output")
plt.plot(t[test], prediction, "--", label="Free run")
plt.xlabel("Time (s)")
plt.ylabel("Output (V)")
plt.legend()
plt.show()
```

![Output figure 2 from Pareto Simulation](../img/notebooks/example_pareto_simulation_02.png)

```text
Validation RRSE and static RMSE (V) (0.004818895218993912, 0.025828300102764913)
Test RRSE 0.004439594792985678
```
