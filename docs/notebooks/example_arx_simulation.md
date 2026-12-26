---
title: "Select and reuse an ARX model (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: Select and reuse an ARX model. Includes runnable Python code cells and output plots."
---

# Select and reuse an ARX model

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_arx_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Compare two lag limits on a simulated first-order plant. Recover the incremental transfer functions and check that the exported SysIdentPy model reproduces the same forecast. Use PYDAQ 0.0.9 with SysIdentPy 0.9.2.

## 1. Generate a record with a constant offset

The output depends on the previous input and output. The offset changes the equilibrium but cancels when comparing two trajectories.

```python
import numpy as np
import matplotlib.pyplot as plt
from pydaq.utils.identification import IdentificationRecord
from pydaq.utils.offline_identification import offline_partition, search_offline

rng = np.random.default_rng(12)
ts = 0.01
u = rng.uniform(0, 4, 500)
y = np.zeros_like(u)
for k in range(1, len(u)):
    y[k] = 0.8 * y[k-1] + 0.2 * u[k-1] + 0.05 + rng.normal(0, 0.002)
t = np.arange(len(u)) * ts
record = IdentificationRecord(u, y, t, 0, 300, len(t), (ts, "simulation"), None)
parts = offline_partition(record, (60, 20, 20), lag=2)
```

## 2. Compare free runs

Use the same validation interval for both candidates. PYDAQ reserves two samples of history in each scored segment and evaluates only the winner on the test interval.

```python
from sysidentpy.basis_function import Polynomial
from sysidentpy.model_structure_selection import FROLS
from sysidentpy.parameter_estimation import LeastSquares

def fit(settings, x_train, y_train):
    lag = settings["lag"]
    model = FROLS(xlag=lag, ylag=lag, n_info_values=2 * lag + 1,
                  basis_function=Polynomial(degree=1), estimator=LeastSquares())
    return model.fit(X=x_train, y=y_train)

result = search_offline(record, parts, [{"lag": 1}, {"lag": 2}], fit)
for row in result.ranked:
    print(row.settings, "validation RRSE", round(row.rrse, 5))
best = result.ranked[0].model
print("Test RRSE", result.test_rrse)
assert len(result.ranked) == 2 and result.test_rrse < 0.05
```

```text
{'lag': 1} validation RRSE 0.01053
{'lag': 2} validation RRSE 0.01074
Test RRSE 0.011427547045828185
```

## 3. Inspect the transfer functions

Read each array in ascending powers of $q=z^{-1}$ or $s$. Expect $H(z) \approx 0.2q/(1-0.8q)$. The inverse Tustin equivalent uses the sample period in seconds. Both representations should have the same DC gain.

```python
from pydaq.utils.arx_transfer import arx_coefficients, inverse_bilinear

b, a = arx_coefficients(best.final_model, best.theta)
bs, denom = inverse_bilinear(b, a, ts)
print("B(q), A(q)", b, a)
print("B(s), A(s)", bs, denom)
np.testing.assert_allclose(b.sum() / a.sum(), bs[0] / denom[0])
```

```text
B(q), A(q) [0.         0.19999049] [ 1.        -0.8002062]
B(s), A(s) [22.21862068 -0.1110931 ] [22.19676877  1.        ]
```

## 4. Reload the model and replay the test interval

Only load trusted files. This example removes its temporary file automatically. To keep the model, save it to a permanent path instead.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from sysidentpy.utils.save_load import save_model, load_model

with TemporaryDirectory() as folder:
    path = str(Path(folder) / "rc.syspy")
    save_model(model=best, file_name=path)
    restored = load_model(file_name=path)

test = parts.test_score
start = test.start - restored.max_lag
prediction = restored.predict(X=u[start:test.stop, None], y=y[start:test.start, None])
forecast = prediction.ravel()[restored.max_lag:]
np.testing.assert_allclose(forecast, result.test_prediction)
plt.plot(t[test], y[test], label="Simulated output")
plt.plot(t[test], forecast, "--", label="Free run")
plt.xlabel("Time (s)")
plt.ylabel("Output (V)")
plt.legend()
plt.show()
```

![Output figure 1 from Arx Simulation](../img/notebooks/example_arx_simulation_01.png)
