---
title: "Design an excitation for an RC circuit (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: Design an excitation for an RC circuit. Includes runnable Python code cells and output plots."
---

# Design an excitation for an RC circuit

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_excitation_design_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Use the nominal time constant of a 2 kΩ, 22 µF circuit to design a PRBS. Then compare its waveform and spectrum with a linear chirp. This example uses the signal generators in PYDAQ 0.0.9 and runs without a board.

## 1. Design the PRBS periods

For a first-order response, the time to settle within 5% is $-\tau\ln(0.05)$. By default, `design_prbs()` designs one complete period (`periods=1`) for fast hardware experiments. Here we explicitly pass `periods=3` to reserve one period each for training, validation, and test when comparing waveforms offline.

```python
import numpy as np
import matplotlib.pyplot as plt
from pydaq.utils.prbs_design import design_prbs
from pydaq.utils.excitation import generate_excitation

tau = 2000 * 22e-6
ts = 0.002
plan = design_prbs(tau, -tau * np.log(0.05), ts, max_duration=3.0, periods=3)
print(f"{plan.bits} bits, {plan.samples_per_bit} samples per bit")
print(f"{plan.period_samples} samples per period, {plan.duration:.3f} s total")
assert tau / 10 <= plan.bit_duration <= tau / 3
```

```text
5 bits, 4 samples per bit
124 samples per period, 0.744 s total
```

## 2. Use the same voltage limits and sample clock

The chirp sweeps from 1 to 50 Hz in each block. Both signals stay between 1 and 4 V. These are ideal commands before any board-specific quantization.

```python
prbs = generate_excitation("prbs", plan.samples, ts, bits=plan.bits, seed=1,
                           samples_per_bit=plan.samples_per_bit, low=1, high=4)
chirp = generate_excitation("chirp", plan.samples, ts, start=1, end=50,
                            sweep="linear", duration=plan.period_samples * ts,
                            amplitude=1.5, bias=2.5)
assert len(prbs.values) == len(chirp.values) == plan.samples
```

## 3. Compare one period

Remove the mean before taking the FFT. Locate the RC cutoff on each spectrum and inspect how much excitation falls on either side.

```python
n = plan.period_samples
fig, axes = plt.subplots(2, 2, figsize=(10, 5), constrained_layout=True)
for (trace, spectrum), name, signal in zip(axes, ["PRBS", "Chirp"], [prbs, chirp]):
    u = signal.values[:n]
    trace.step(np.arange(n) * ts, u, where="post")
    trace.set(xlabel="Time (s)", ylabel=f"{name} (V)")
    spectrum.plot(np.fft.rfftfreq(n, ts), abs(np.fft.rfft(u - u.mean())) / n)
    spectrum.axvline(1 / (2 * np.pi * tau), color="tab:red", label="RC cutoff")
    spectrum.set(xlabel="Frequency (Hz)", ylabel="FFT magnitude / N (V)", xlim=(0, 80))
    spectrum.legend()
plt.show()
```

![Output figure 1 from Excitation Design Simulation](../img/notebooks/example_excitation_design_simulation_01.png)

Try doubling the sample period. Check which bit durations remain possible on the new grid. On hardware, use the measured step response to account for the actual circuit.
