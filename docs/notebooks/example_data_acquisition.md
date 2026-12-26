---
title: "Data acquisition (Hardware notebook)"
description: "PYDAQ hardware Jupyter notebook: Data acquisition. Includes runnable Python code cells and output plots."
---

# Data acquisition

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_data_acquisition.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Reads analog inputs every `ts` seconds, plots them when the session ends, and saves `time.dat`, `data.dat` (one column per channel), and `timing.json` inside a timestamped `data_acquisition_YYYY-MM-DD_HH-MM-SS/` folder on your Desktop by default.

Set `board` to `"arduino"` or `"nidaq"`. Arduino needs the PYDAQ firmware (**Tools → Hardware Setup** in `pydaq.gui()`) and its serial port (`COM3`, `/dev/ttyACM0`, `/dev/ttyUSB0`). NI-DAQ needs the NI-DAQmx driver and the device name shown in NI MAX (`Dev1`).

Set `PYDAQ_ARDUINO_PORT` or edit the port in the first code cell to match your Arduino.

Guides: [Arduino](https://pydaq.org/data_acquisition_arduino/) · [NI-DAQ](https://pydaq.org/data_acquisition_nidaq/)

```python
from os import getenv
from pydaq.data_acquisition import DataAcquisition

board = "arduino"  # or "nidaq"
port = getenv("PYDAQ_ARDUINO_PORT", "COM3")
ts = 0.5           # sample period [s]

if board == "arduino":
    g = DataAcquisition(com=port, channels=["A0", "A1"], ts=ts, session_duration=10.0, plot_mode="end")
    g.data_acquisition_arduino()
else:
    g = DataAcquisition(device="Dev1", channels=["ai0", "ai1"], terminal="Diff", ts=ts, session_duration=10.0, plot_mode="end")
    g.data_acquisition_nidaq()
```

![Output figure 1 from Data Acquisition](../img/notebooks/example_data_acquisition_01.png)

```text

[PYDAQ] Running Data Acquisition...

[PYDAQ] Thread finished. Total time: 10.50131s | Cycles processed: 21 | Avg per cycle: 0.50006s

[PYDAQ] Saving data ...

[PYDAQ] Data saved to ~/Área de trabalho/data_acquisition_2026-12-25_21-29-09 ...

[PYDAQ] Generating plot at the end of acquisition...
```

Each channel keeps its times (`g.time_var`) and voltages (`g.data`):

```python
for ch in g.channels:
    print(ch, len(g.data[ch]), "samples, first ones:", g.data[ch][:3])
```

```text
A0 21 samples, first ones: [0.0, 0.0, 0.0]
A1 21 samples, first ones: [0.0, 0.0, 0.0]
```

## Filter while acquiring

Pass filter coefficients to filter every channel as it is read: `(b, a)` for an IIR filter, `b` alone for an FIR filter.
The cutoff must stay below half the sampling rate. Compare filter designs in `simulation/example_digital_filters_simulation.ipynb`.

```python
from scipy import signal

b, a = signal.butter(N=3, Wn=0.2, fs=1 / ts)  # 0.2 Hz low-pass

if board == "arduino":
    g_filt = DataAcquisition(com=port, channels=["A0", "A1"], ts=ts, session_duration=10.0, plot_mode="end")
    g_filt.data_acquisition_arduino(filter_coefs=(b, a))
else:
    g_filt = DataAcquisition(device="Dev1", channels=["ai0", "ai1"], terminal="Diff", ts=ts, session_duration=10.0, plot_mode="end")
    g_filt.data_acquisition_nidaq(filter_coefs=(b, a))

print("filtered:", g_filt.data_filtered[g_filt.channels[0]][:3])
```

![Output figure 2 from Data Acquisition](../img/notebooks/example_data_acquisition_02.png)

```text

[PYDAQ] Running Data Acquisition...

[PYDAQ] Thread finished. Total time: 10.50120s | Cycles processed: 21 | Avg per cycle: 0.50006s

[PYDAQ] Saving data ...

[PYDAQ] Data saved to ~/Área de trabalho/data_acquisition_2026-12-25_21-29-22 ...

[PYDAQ] Generating plot at the end of acquisition...
filtered: [0.0, 0.0, 0.0]
```
