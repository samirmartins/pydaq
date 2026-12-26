---
title: "FIR and IIR filters (Simulation notebook)"
description: "PYDAQ offline simulation Jupyter notebook: FIR and IIR filters. Includes runnable Python code cells and output plots."
---

# FIR and IIR filters

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/simulation/example_digital_filters_simulation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Designs two low-pass filters with SciPy and applies them sample by sample, as PYDAQ does while it acquires.
Runs offline, without hardware.

- **FIR**: always stable, needs more coefficients. Pass `b` to `DataAcquisition(...).data_acquisition_arduino(filter_coefs=b)`.
- **IIR** (Butterworth): sharper with fewer coefficients. Pass `(b, a)`.

```python
import numpy as np
import matplotlib.pyplot as plt
from scipy import signal
from pydaq.data_driven_control import DiscreteFilter

fs, cutoff = 100.0, 6.0  # sampling rate and cutoff [Hz]
t = np.arange(0, 2.0, 1 / fs)
noisy = 2.5 + np.sin(2 * np.pi * 2 * t) + 0.45 * np.sin(2 * np.pi * 30 * t)  # 2 Hz signal, 30 Hz interference

filters = {
    "FIR, 21 taps": (signal.firwin(numtaps=21, cutoff=cutoff, fs=fs), [1.0]),
    "IIR, order 4": signal.butter(N=4, Wn=cutoff, fs=fs),
}

fig, (time_ax, freq_ax) = plt.subplots(2, 1, figsize=(8, 6))
time_ax.plot(t, noisy, color="0.75", label="raw")
for label, (b, a) in filters.items():
    f = DiscreteFilter(numerator=b, denominator=a)
    time_ax.plot(t, [f.update(x) for x in noisy], label=label)
    w, h = signal.freqz(b, a, fs=fs)
    freq_ax.plot(w, 20 * np.log10(np.maximum(np.abs(h), 1e-6)), label=label)

time_ax.set_xlabel("Time [s]"); time_ax.legend()
freq_ax.axvline(cutoff, color="r", linestyle=":")
freq_ax.set_ylim(-80, 5); freq_ax.set_xlabel("Frequency [Hz]"); freq_ax.set_ylabel("Gain [dB]"); freq_ax.legend()
plt.tight_layout()
plt.show()
```

![Output figure 1 from Digital Filters Simulation](../img/notebooks/example_digital_filters_simulation_01.png)

Both filters remove the 30 Hz interference and both delay the signal: that delay is the price of filtering in real time.
