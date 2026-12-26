---
title: "Signal generation (Hardware notebook)"
description: "PYDAQ hardware Jupyter notebook: Signal generation. Includes runnable Python code cells and output plots."
---

# Signal generation

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_signal_generation.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

`SignalGeneration` writes a waveform to one or more analog or PWM outputs and plots the output commands sent to the board.
In Arduino mode, `SignalGeneration` drives any board-supported PWM pin (such as `D3` or `D9` on Uno/Mega) with analog levels in `[0, 5] V` (mapped to 8-bit PWM `0–255`), as well as fast digital `0 V` / `5 V` switching. Connect `D3` (or another PWM pin) through a 2 kΩ resistor to `A0` and a 22 µF capacitor from `A0` to Arduino GND to smooth the PWM output. In NI-DAQ mode, `SignalGeneration` drives an analog output channel directly.

When saving is enabled, PYDAQ saves `time.dat` and `timing.json` inside a timestamped `signal_generation_YYYY-MM-DD_HH-MM-SS/` folder.

Set `board` to `"arduino"` or `"nidaq"`. Arduino needs the PYDAQ firmware (**Tools → Hardware Setup** in `pydaq.gui()`) and its serial port (`COM3`, `/dev/ttyACM0`, `/dev/ttyUSB0`). NI-DAQ needs the NI-DAQmx driver and the device name shown in NI MAX (`Dev1`).

Set `PYDAQ_ARDUINO_PORT` or edit the port in the first code cell to match your Arduino.

Guides: [Arduino](https://pydaq.org/signal_generation_arduino/) · [NI-DAQ](https://pydaq.org/signal_generation_nidaq/)

```python
from os import getenv

import numpy as np
from pydaq.signal_generation import SignalGeneration

board = "arduino"  # or "nidaq"
port = getenv("PYDAQ_ARDUINO_PORT", "COM3")

if board == "arduino":
    ts = 0.01
    t = np.arange(0, 4.0, ts)
    # Continuous [0, 5] V sine wave driven as 0-255 PWM on a PWM-capable pin
    wave = 2.5 + 2.5 * np.sin(2 * np.pi * 0.5 * t)
    s = SignalGeneration(data=wave, com=port, channels=["D3"], ts=ts, plot_mode="end")
    s.signal_generation_arduino()
else:
    ts = 0.2
    t = np.arange(0, 10.0, ts)
    wave = 2.5 + 2.5 * np.sin(2 * np.pi * 0.2 * t)
    s = SignalGeneration(data=wave, device="Dev1", channels=["ao0"], ts=ts, plot_mode="end")
    s.signal_generation_nidaq()
```

![Output figure 1 from Signal Generation](../img/notebooks/example_signal_generation_01.png)

```text

[PYDAQ] Running Signal Generation...

[PYDAQ] Thread finished. Total time: 4.00128s | Cycles processed: 400 | Avg per cycle: 0.01000s

[PYDAQ] Generating plot at the end of acquisition...
```

To drive several outputs, pass one column per channel, for example `data=np.column_stack([wave, 5 - wave])` with `channels=["D3", "D10"]`.
Built-in waveform generators (`step`, `sine`, `square`, `chirp`, `prbs`, `multisine`) are also available in `pydaq.utils.excitation` and in the desktop **Signal Generation** interface.
