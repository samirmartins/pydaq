---
title: "PRBS excitation (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: PRBS excitation. Includes runnable Python code cells and output plots."
---

# PRBS excitation

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_prbs_and_signals_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

A PRBS switches between two levels in a pseudo-random but repeatable pattern, which excites a plant over a wide
band of frequencies for system identification. Runs offline, without hardware.

- `prbs_bits`: length of the shift register; the pattern repeats every $2^n - 1$ bits.
- `prbs_var_tb`: samples held per bit; larger values move the energy to lower frequencies, for slow plants.
- `prbs_seed`: starting state, from $0$ to $2^n - 2$, so that an experiment can be repeated.

```python
import numpy as np
import matplotlib.pyplot as plt
from pydaq.utils.signals import Signal

ts = 0.2  # sample period [s]
fig, (time_ax, freq_ax) = plt.subplots(2, 1, figsize=(8, 5))

for var_tb in (1, 4):
    u = np.asarray(Signal(prbs_bits=6, prbs_seed=42, prbs_var_tb=var_tb).prbs_final(cycles=120, ao_max=5.0, ao_min=0.0))
    time_ax.step(np.arange(len(u)) * ts, u, where="post", label=f"var_tb = {var_tb}")
    freq_ax.plot(np.fft.rfftfreq(len(u), d=ts), np.abs(np.fft.rfft(u - u.mean())), label=f"var_tb = {var_tb}")

time_ax.set_xlabel("Time [s]"); time_ax.set_ylabel("Voltage [V]"); time_ax.legend()
freq_ax.set_xlabel("Frequency [Hz]"); freq_ax.set_ylabel("|FFT|")
plt.tight_layout()
plt.show()
```

![Output figure 1 from Prbs And Signals Simulation](../img/notebooks/example_prbs_and_signals_simulation_01.png)

Use the same `prbs_bits`, `prbs_seed` and `var_tb` in `examples/hardware/example_system_identification.ipynb`.
