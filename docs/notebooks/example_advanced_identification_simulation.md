---
title: "Compare nonlinear models on one experiment (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: Compare nonlinear models on one experiment. Includes runnable Python code cells and output plots."
---

# Compare nonlinear models on one experiment

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_advanced_identification_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Can a polynomial capture a sinusoidal input nonlinearity? Compare term selection, information criteria and regularization while keeping the input, noise and split fixed. Use PYDAQ 0.0.9 and SysIdentPy 0.9.2.

## 1. Simulate a nonlinear plant

The output retains 65% of its previous value. The sine depends on the preceding input. Keep the last 200 samples for validation.

```python
import matplotlib.pyplot as plt
import numpy as np
from pydaq.system_identification import SystemIdentification
from pydaq.utils.identification import IdentificationRecord

rng = np.random.default_rng(27)
ts = 0.01
u = rng.uniform(-np.pi, np.pi, 800)
t = ts * np.arange(len(u))
y = np.zeros_like(u)
for k in range(1, len(y)):
    y[k] = 0.65*y[k-1] + 0.4*np.sin(u[k-1]) + rng.normal(0, 0.01)
record = IdentificationRecord(u, y, t, 0, 600, len(t), (ts, "simulation"), None)
```

## 2. Change one setting at a time

The baseline uses FROLS, AIC, least squares and a quadratic polynomial. BIC changes the penalty for additional terms. AOLS uses a term limit instead of AIC. Ridge changes the estimator. The Fourier model adds one harmonic to the polynomial features.

The examples use the internal PYDAQ 0.0.9 fitting routine to run without a desktop window. Each free run uses two measured samples for initialization. Lower validation RRSE is better.

```python
cases = {
    "FROLS / AIC": {},
    "FROLS / BIC": dict(information_criterion="bic"),
    "AOLS": dict(selection_method="aols", aols_terms=4),
    "FROLS / Ridge": dict(estimator="RidgeRegression", estimator_options={"alpha": 0.03}),
    "FROLS / Fourier": dict(basis="fourier", fourier_harmonics=1, fourier_period=2*np.pi),
}
fits = {}
print(f"{'Configuration':20} {'Terms':>6} {'RRSE':>9}")
for name, options in cases.items():
    experiment = SystemIdentification(degree=2, inp_lag=2, out_lag=2, ext_lsq=False,
                          num_info_values=6, save=False, **options)
    fit = experiment._fit_record(record)
    fits[name] = fit
    assert fit.model.max_lag == 2 and np.isfinite(fit.rrse)
    print(f"{name:20} {len(fit.model.theta):6} {fit.rrse:9.4f}")
```

```text
Configuration         Terms      RRSE
FROLS / AIC               2    0.6113
FROLS / BIC               2    0.6113
AOLS                      4    0.6016
FROLS / Ridge             2    0.6113
FROLS / Fourier           5    0.0371
```

## 3. Inspect the free runs

Compare the baseline with the lowest validation error. The Fourier basis includes the true sine term. Try replacing the sine with a quadratic and rerun the comparison. Use a separate test record before reporting generalization performance.

```python
winner = min(fits, key=lambda name: fits[name].rrse)
score = slice(record.split + 2, record.end)
fig, ax = plt.subplots(figsize=(10, 3.5))
ax.plot(t[score], y[score], color="#142f50", label="Simulated output")
for name, color in zip(dict.fromkeys(["FROLS / AIC", winner]), ["#b34a21", "#007776"]):
    ax.plot(t[score], fits[name].prediction.ravel()[2:], "--", color=color, label=name)
ax.set(xlabel="Time (s)", ylabel="Output", title="Validation after initialization")
ax.legend(ncol=3)
plt.show()
```

![Output figure 1 from Advanced Identification Simulation](../img/notebooks/example_advanced_identification_simulation_01.png)
