---
title: "NARX model selection (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: NARX model selection. Includes runnable Python code cells and output plots."
---

# NARX model selection

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_narx_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Select a polynomial NARX model using PYDAQ offline partitioning and SysIdentPy. Linear ARX is simply the special case `degree=1`; increasing `degree` captures nonlinear dynamics.

## 1. Simulate a nonlinear plant and partition 60 / 20 / 20

```python
import numpy as np
import matplotlib.pyplot as plt
from pydaq.utils.identification import IdentificationRecord
from pydaq.utils.offline_identification import offline_partition, search_offline

rng = np.random.default_rng(12)
ts = 0.01
u = rng.uniform(0.0, 4.0, 500)
y = np.zeros_like(u)
for k in range(1, len(u)):
    y[k] = 0.75 * y[k - 1] + 0.20 * u[k - 1] + 0.03 * u[k - 1] ** 2 + rng.normal(0, 0.005)

t = np.arange(len(u)) * ts
record = IdentificationRecord(u, y, t, 0, 300, len(t), (ts, "simulation"), None)
parts = offline_partition(record, (60, 20, 20), lag=2)
```

## 2. Compare ARX (`degree=1`) and NARX (`degree=2`) candidates

All candidates are ranked on the same validation interval; only the winner is scored on the reserved test set.

```python
from sysidentpy.basis_function import Polynomial
from sysidentpy.model_structure_selection import FROLS
from sysidentpy.parameter_estimation import LeastSquares

def fit(settings, x_train, y_train):
    lag, degree = settings["lag"], settings["degree"]
    model = FROLS(xlag=lag, ylag=lag, n_info_values=5,
                  basis_function=Polynomial(degree=degree), estimator=LeastSquares())
    return model.fit(X=x_train, y=y_train)

candidates = [
    {"lag": 1, "degree": 1},  # linear ARX
    {"lag": 1, "degree": 2},  # nonlinear NARX
    {"lag": 2, "degree": 2},  # higher-lag NARX
]
result = search_offline(record, parts, candidates, fit)
for row in result.ranked:
    print(f"lag={row.settings['lag']}, degree={row.settings['degree']} -> validation RRSE = {row.rrse:.5f}")
best = result.ranked[0].model
print(f"Winner test RRSE = {result.test_rrse:.5f}")
assert result.test_rrse < 0.02
```

```text
lag=2, degree=2 -> validation RRSE = 0.01566
lag=1, degree=1 -> validation RRSE = 0.10935
lag=1, degree=2 -> validation RRSE = 0.28580
Winner test RRSE = 0.01777
```

## 3. Save, reload, and plot the free-run forecast

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from sysidentpy.utils.save_load import save_model, load_model

with TemporaryDirectory() as folder:
    path = str(Path(folder) / "narx_model.syspy")
    save_model(model=best, file_name=path)
    restored = load_model(file_name=path)

test = parts.test_score
start = test.start - restored.max_lag
forecast = restored.predict(X=u[start:test.stop, None], y=y[start:test.start, None]).ravel()[restored.max_lag:]
np.testing.assert_allclose(forecast, result.test_prediction)

plt.figure(figsize=(8, 3.5))
plt.plot(t[test], y[test], label="Measured (test)")
plt.plot(t[test], forecast, "--", label="NARX free-run forecast")
plt.xlabel("Time (s)"); plt.ylabel("Output (V)"); plt.legend()
plt.tight_layout()
plt.show()
```

![Output figure 1 from Narx Simulation](../img/notebooks/example_narx_simulation_01.png)
