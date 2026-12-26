---
title: "Live identification of an RC circuit (Hardware notebook)"
description: "PYDAQ hardware Jupyter notebook: Live identification of an RC circuit. Includes runnable Python code cells and output plots."
---

# Live identification of an RC circuit

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_live_identification.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

Follow a first-order model continuously as new samples arrive. This example uses the live acquisition and fitting routines in PYDAQ 0.0.9. Live identification starts fitting as soon as at least 10 samples are available (without waiting for multiple complete PRBS periods) and applies the exact requested validation split.

## 1. Check the connections

For Arduino, connect `D3` (or another PWM pin such as `D3`) through 2 kΩ to `A0` and a 22 µF capacitor from `A0` to GND. Upload the PYDAQ firmware and check the serial port. For NI-DAQ, use `ao0` and `ai0` with the correct differential return and device name. Verify that the circuit accepts 0–5 V. Close other applications using the device.

The first cell only prepares the experiment. The next one drives the output for about five seconds.

```python
from os import getenv
import numpy as np
import matplotlib.pyplot as plt
from pydaq.get_model import GetModel
from pydaq.utils.live_identification import LiveHistory, live_record

board = "arduino"  # or "nidaq"
channels = {
    "arduino": dict(com=getenv("PYDAQ_ARDUINO_PORT", "COM3"), ai_channels=["A0"], ao_channels=["D3"]),
    "nidaq": dict(device="Dev1", terminal="Diff", ai_channels=["ai0"], ao_channels=["ao0"]),
}
g = GetModel(**channels[board], ts=0.01, prbs_bits=6, prbs_seed=17, var_tb=1,
             start_save_time=0, degree=1, inp_lag=1, out_lag=1,
             ext_lsq=False, num_info_values=3, save=False)
signal = g._live_excitation(board)
block = signal.block_samples
phase = int(board == "arduino")
print(f"One period: {block} samples. Window: {3*block} samples.")
```

```text
One period: 63 samples. Window: 189 samples.
```

## 2. Start the experiment

Live identification fits models on rolling windows starting as soon as enough samples are collected (minimum 10 samples), splitting each window with the exact `percent=30` validation share rather than waiting for two complete PRBS periods. Here the notebook logs a fit early in the first period and then once per period, stopping automatically after eight periods.

```python
def collect():
    scores = []
    latest = None
    next_end = max(20, block // 2)

    def fit_ready_windows(count):
        nonlocal next_end, latest
        while next_end <= min(count, 8 * block):
            end = next_end
            next_end += block
            try:
                record = live_record(history, end, signal.period, window=3 * block,
                                     percent=30)
                fit = g._fit_record(record)
            except ValueError as error:
                print(error)
                continue
            latest = record, fit
            scores.append((record.time[-1], fit.rrse))
            print(f"{record.time[-1]:6.2f} s   validation RRSE {fit.rrse:.4f}", flush=True)

    def update(session):
        if history.count >= 8 * block:
            session.request_stop()
            return
        fit_ready_windows(history.count)

    with LiveHistory() as history:
        g._run_live_acquisition(board, signal, history, update)
        if g.identification_error:
            raise RuntimeError(g.identification_error)
        fit_ready_windows(history.count)
    if latest is None:
        raise RuntimeError("No usable window. Check the measured signal and sampling period.")
    return np.array(scores), latest

scores, (record, fit) = collect()
```

```text
  0.31 s   validation RRSE 0.0230
  0.94 s   validation RRSE 0.0105
  1.57 s   validation RRSE 0.0131
  2.20 s   validation RRSE 0.0136
  2.83 s   validation RRSE 0.0137
  3.46 s   validation RRSE 0.0122
  4.09 s   validation RRSE 0.0132
  4.72 s   validation RRSE 0.0133

[PYDAQ] Thread finished. Total time: 5.07451s | Cycles processed: 507 | Avg per cycle: 0.01001s
```

## 3. Inspect the last free run

The first validation sample initializes the model. The plot compares only forecasts. Successive windows overlap, so these scores describe the live experiment rather than an independent test.

```python
lag = fit.model.max_lag
valid = slice(record.split + lag, record.end)
fig, (top, bottom) = plt.subplots(2, 1, figsize=(9, 5), constrained_layout=True)
top.plot(scores[:, 0], scores[:, 1], "o-", color="#006969")
top.set(xlabel="Window end (s)", ylabel="Validation RRSE")
bottom.plot(record.time[valid], record.response[valid], label="Measured", color="#163453")
bottom.plot(record.time[valid], fit.prediction.ravel()[lag:], "--", label="Free run", color="#b34a21")
bottom.set(xlabel="Experiment time (s)", ylabel="Output (V)")
bottom.legend()
plt.show()
```

![Output figure 1 from Live Identification](../img/notebooks/example_live_identification_01.png)
