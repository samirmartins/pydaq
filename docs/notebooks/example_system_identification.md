---
title: "System identification (Hardware notebook)"
description: "PYDAQ hardware Jupyter notebook: System identification. Includes runnable Python code cells and output plots."
---

# System identification

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_system_identification.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Connect `D3` through a 2 kΩ resistor to `A0` and connect a 22 µF capacitor from `A0` to Arduino GND. To use another PWM pin, such as `D9`, update `ao_channels` accordingly.
In Arduino mode the input switches between 0 V and 5 V with a PRBS. Each bit lasts 20 ms. The Arduino samples every 5 ms and SysIdentPy fits a linear, first-order model of the RC. Using a linear basis avoids redundant polynomial terms for the two-level excitation.
The model, its terms, and a validation plot are shown when the session ends. PYDAQ saves `time.dat`, `input_time.dat`, `input.dat`, `output.dat`, and `timing.json` in a timestamped `system_identification_YYYY-MM-DD_HH-MM-SS/` folder. Select **Save model…** to export the model in SysIdentPy's `.syspy` format.

Set `board` to `"arduino"` or `"nidaq"`. Arduino needs the PYDAQ firmware (**Tools → Hardware Setup** in `pydaq.gui()`) and its serial port (`COM3`, `/dev/ttyACM0`, `/dev/ttyUSB0`). NI-DAQ needs the NI-DAQmx driver and the device name shown in NI MAX (`Dev1`).

Set `PYDAQ_ARDUINO_PORT` or edit the port in the first code cell to match your Arduino.

Guides: [Arduino](https://pydaq.org/system_identification_arduino/) · [NI-DAQ](https://pydaq.org/system_identification_nidaq/)

## Optional automatic PRBS design
Set `automatic_prbs = True` below (the default in the desktop GUI) to replace the manual sequence with a preliminary 0–5 V step and one complete automatically designed PRBS period. For the 44 ms RC, the automatic example uses 5 ms sampling on either board. Verify the voltage range and wiring first. On NI-DAQ use `ao0` and `ai0` with a differential return. If the response does not settle or the timing is unsuitable, inspect the reported reason before retrying. The saved output below uses the manual settings.

```python
from os import getenv

import numpy as np
from pydaq.system_identification import SystemIdentification

board = "arduino"  # or "nidaq"
automatic_prbs = False
port = getenv("PYDAQ_ARDUINO_PORT", "COM3")

channels = {
    "arduino": dict(com=port, ai_channels=["A0"], ao_channels=["D3"]),
    "nidaq": dict(device="Dev1", ai_channels=["ai0"], ao_channels=["ao0"], terminal="Diff"),
}
if automatic_prbs or board == "arduino":
    settings = dict(ts=0.005, session_duration=12.0, start_save_time=0.0,
                    degree=1, out_lag=1, inp_lag=1, num_info_values=3, ext_lsq=False)
    if not automatic_prbs:
        settings.update(prbs_bits=9, var_tb=4)
else:
    settings = dict(ts=0.5, session_duration=100.0, prbs_bits=6, var_tb=1,
                    degree=2, out_lag=2, inp_lag=2)

g = SystemIdentification(**channels[board], **settings, automatic_prbs=automatic_prbs,
             plot_mode="end", prbs_seed=42)
if board == "arduino":
    g.system_identification_arduino()
else:
    g.system_identification_nidaq()
if g.identification_error:
    raise RuntimeError(g.identification_error)

if settings["degree"] == 1:
    # SysIdentPy regressor code 1001 denotes y(k-1).
    output_lag = g.final_model[:, 0] == 1001
    if np.any(output_lag):
        pole = float(g.theta[output_lag, 0][0])
        if 0 < pole < 1:
            print(f"Identified time constant = {-1e3 * g.ts / np.log(pole):.1f} ms (nominal 44 ms)")

if automatic_prbs:
    plan = g.prbs_design
    print(f"{plan.bits} bits, {plan.samples_per_bit} samples/bit, {plan.periods} periods")
    print(f"Step estimate: {1000*g.prbs_selection.tau:.1f} ms")
```

![Output figure 1 from System Identification](../img/notebooks/example_system_identification_01.png)

![Output figure 2 from System Identification](../img/notebooks/example_system_identification_02.png)

```text

[PYDAQ] Starting System Identification...

[PYDAQ] Thread finished. Total time: 12.01551s | Cycles processed: 2401 | Avg per cycle: 0.00500s

[PYDAQ] Data saved ...

[PYDAQ] Identifying model...

[PYDAQ] Root relative squared error: 0.012787577502378291
 Regressors           Parameters               ERR
     y(k-1)           8.9344E-01    9.92028154E-01
          1           4.4295E-03    8.43602548E-01
    x1(k-1)           1.0467E-01    4.57780439E-02
Identified time constant = 44.4 ms (nominal 44 ms)
```

The parameters of the model stay in `g.theta`, one per term.
