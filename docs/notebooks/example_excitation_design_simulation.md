---
title: "Excitation design and comparison (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: Excitation design and comparison. Includes runnable Python code cells and output plots."
---

# Excitation design and comparison

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_excitation_design_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Design a PRBS from a plant time constant and compare four PYDAQ excitations (`prbs`, `chirp`, `multisine`, `aprbs`) on the same first-order plant. Runs offline without hardware.

## 1. Design a PRBS from the time constant

```python
import numpy as np
import matplotlib.pyplot as plt
from pydaq.utils.prbs_design import design_prbs
from pydaq.utils.excitation import prepare_excitation

tau = 2000 * 22e-6          # 44 ms RC time constant
ts = 0.01                   # 10 ms sample period
settling = -tau * np.log(0.05)
plan = design_prbs(tau, settling, ts, max_duration=3.0, periods=3)
print(f"PRBS: {plan.bits} bits, {plan.samples_per_bit} samples/bit, {plan.period_samples} samples/period ({plan.duration:.2f} s)")
```

```text
PRBS: 4 bits, 1 samples/bit, 15 samples/period (0.45 s)
```

## 2. Generate and compare waveforms

Each excitation uses the same voltage bounds (`0.5` to `4.5 V`) and duration. Compare their spectra against the plant cutoff frequency and check the resulting 1st-order ARX test error.

```python
from scipy.signal import lfilter, periodogram
from sysidentpy.basis_function import Polynomial
from sysidentpy.model_structure_selection import FROLS
from sysidentpy.parameter_estimation import LeastSquares

duration = 4.0
specs = {
    "prbs": dict(bits=plan.bits, seed=42, samples_per_bit=plan.samples_per_bit, low=0.5, high=4.5),
    "chirp": dict(start=0.5, end=20.0, sweep="linear", duration=2.0, amplitude=2.0, bias=2.5),
    "multisine": dict(period=2.0, frequencies=[1.0, 2.5, 5.0, 10.0], amplitudes=[0.6, 0.5, 0.4, 0.3], phases=None, bias=2.5, seed=19),
    "aprbs": dict(low=0.5, high=4.5, base=2.5, min_hold=0.02, max_hold=0.12, seed=19),
}

a_true = np.exp(-ts / tau)
b_true = 1.0 - a_true
rng = np.random.default_rng(7)
cutoff = 1.0 / (2 * np.pi * tau)

fig, axes = plt.subplots(len(specs), 2, figsize=(10, 7), sharex="col", constrained_layout=True)
print(f"{"Excitation":12s} {"a_hat":>8s} {"b_hat":>8s} {"Test RRSE":>10s}")
for (name, opts), (ax_t, ax_f) in zip(specs.items(), axes):
    u = prepare_excitation(name, ts, duration, opts, (0.5, 4.5)).applied
    y = lfilter([0.0, b_true], [1.0, -a_true], u) + rng.normal(0, 0.01, len(u))
    split = int(0.7 * len(u))
    model = FROLS(xlag=1, ylag=1, n_info_values=2, basis_function=Polynomial(degree=1), estimator=LeastSquares())
    model.fit(X=u[:split, None], y=y[:split, None])
    yhat = model.predict(X=u[split:, None], y=y[split:, None]).ravel()
    rrse = np.linalg.norm(y[split:] - yhat) / np.linalg.norm(y[split:] - y[split:].mean())
    params = dict(zip(model.final_model[:, 0], model.theta.ravel()))
    print(f"{name:12s} {params.get(1001, 0):8.4f} {params.get(2001, 0):8.4f} {rrse:10.5f}")

    t_plot = np.arange(min(len(u), 200)) * ts
    ax_t.step(t_plot, u[:len(t_plot)], where="post")
    ax_t.set_ylabel(f"{name}\n(V)")
    f, psd = periodogram(u - u.mean(), fs=1 / ts)
    ax_f.semilogy(f, psd + 1e-12)
    ax_f.axvline(cutoff, color="tab:red", linestyle="--")
    ax_f.set_xlim(0, 30)

axes[-1, 0].set_xlabel("Time (s)")
axes[-1, 1].set_xlabel("Frequency (Hz) - dashed: RC cutoff")
plt.show()
```

![Output figure 1 from Excitation Design Simulation](../img/notebooks/example_excitation_design_simulation_01.png)

```text
Excitation      a_hat    b_hat  Test RRSE
prbs           0.7963   0.2036    0.01898
chirp          0.7965   0.2034    0.02637
multisine      0.7968   0.2032    0.01713
aprbs          0.7963   0.2038    0.01088
```
