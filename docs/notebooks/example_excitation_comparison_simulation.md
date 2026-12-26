---
title: "Which excitation identifies the plant best? (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: Which excitation identifies the plant best?. Includes runnable Python code cells and output plots."
---

# Which excitation identifies the plant best?

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_excitation_comparison_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Compare seven inputs on a first-order plant with a 40 ms sample period. Use the same eight-second budget, voltage limits and noise sequence. Periodic waveforms may end early to preserve complete blocks. Run with PYDAQ 0.0.9.

## 1. Generate the applied inputs

The limits bound amplitude. They do not equalize signal power. Check the AC RMS alongside the spectrum.

```python
import numpy as np
import matplotlib.pyplot as plt
from pydaq.utils.excitation import prepare_excitation

ts = 0.04
settings = {
    "prbs": dict(bits=5, seed=101, samples_per_bit=2, low=.5, high=4.5),
    "aprbs": dict(low=.5, high=4.5, base=2.5, min_hold=.08, max_hold=.28, seed=19),
    "multisine": dict(period=1.6, frequencies=[1.25, 2.5, 3.75, 5],
                      amplitudes=[.65, .55, .45, .35], phases=None, bias=2.5, seed=19),
    "chirp": dict(start=.8, end=8, sweep="linear", duration=1.6, amplitude=2, bias=2.5),
    "band_limited_noise": dict(low_frequency=1, high_frequency=8, rms=.45, bias=2.5, seed=19),
    "ternary": dict(low=.5, middle=2.5, high=4.5, hold=.12, seed=19),
    "double_pulse": dict(base=2.5, first_level=4.5, second_level=.5,
                         lead=.16, first=.24, gap=.2, second=.24, tail=.36),
}
waves = {name: prepare_excitation(name, ts, 8, options, (0.5, 4.5)).applied
         for name, options in settings.items()}
assert len(waves) == 7
```

## 2. Compare the time traces and spectra

Remove the mean before computing the one-sided power spectral density. The dashed line marks the plant cutoff. Check how much energy lies on each side of it.

```python
from scipy.signal import periodogram

pole = 0.8
cutoff = -np.log(pole)/(2*np.pi*ts)
fig, axes = plt.subplots(len(waves), 2, figsize=(10, 11), sharex="col", constrained_layout=True)
for (name, u), (left, right) in zip(waves.items(), axes):
    left.step(np.arange(len(u))*ts, u, where="post", color="#006969")
    left.set(ylim=(0, 5), ylabel="V", title=name.replace("_", " ").upper())
    f, power = periodogram(u, fs=1/ts, detrend="constant")
    right.plot(f, power, color="#18375b")
    right.axvline(cutoff, color="#b34a21", ls="--")
    right.set(ylabel="V²/Hz", title=f"{len(u)} samples, AC RMS {np.std(u):.2f} V")
axes[-1, 0].set_xlabel("Time (s)")
axes[-1, 1].set_xlabel("Frequency (Hz)")
plt.show()
```

![Output figure 1 from Excitation Comparison Simulation](../img/notebooks/example_excitation_comparison_simulation_01.png)

## 3. Test every estimate on the same independent input

Fit $y[k] = a y[k-1] + b u[k-1]$ by least squares. The true coefficients are 0.8 and 0.2. Noise affects the measurements only. Compare free runs on a new input from the same initial state. This is one experiment per signal, so the ranking can change with the noise seed.

```python
def response(u, a, b):
    y = np.zeros(len(u))
    for k in range(1, len(u)):
        y[k] = a*y[k-1] + b*u[k-1]
    return y

rng = np.random.default_rng(12)
noise = rng.normal(0, 0.02, 200)
test_u = rng.uniform(0.5, 4.5, 200)
target = response(test_u, pole, 1-pole)[1:]
print(f"{'Excitation':20} {'a':>8} {'b':>8} {'Test RRSE':>12}")
for name, u in waves.items():
    y = response(u, pole, 1-pole) + noise[:len(u)]
    X = np.column_stack((y[:-1], u[:-1]))
    (a, b), _, rank, _ = np.linalg.lstsq(X, y[1:], rcond=None)
    prediction = response(test_u, a, b)[1:]
    rrse = np.linalg.norm(target-prediction) / np.linalg.norm(target-target.mean())
    assert rank == 2 and np.isfinite(rrse)
    print(f"{name:20} {a:8.4f} {b:8.4f} {rrse:12.5f}")
```

```text
Excitation                  a        b    Test RRSE
prbs                   0.7999   0.2000      0.00092
aprbs                  0.7986   0.2013      0.00637
multisine              0.7994   0.2004      0.00385
chirp                  0.7997   0.2003      0.00249
band_limited_noise     0.7982   0.2016      0.00810
ternary                0.7991   0.2009      0.00435
double_pulse           0.8011   0.1989      0.00539
```
