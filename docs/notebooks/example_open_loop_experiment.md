---
title: "Open-loop experiment (step response and custom waveforms) (Hardware notebook)"
description: "PYDAQ hardware Jupyter notebook: Open-loop experiment (step response and custom waveforms). Includes runnable Python code cells and output plots."
---

# Open-loop experiment (step response and custom waveforms)

[View or download `.ipynb` on GitHub](https://github.com/samirmartins/pydaq/blob/main/examples/hardware/example_open_loop_experiment.ipynb) · [All Jupyter notebooks](../jupyter_notebooks.md)

`OpenLoopExperiment` runs simultaneous signal generation and data acquisition.
In step mode, it holds the output at `step_min`, switches it to `step_max` at `step_time`, and records the response. You can also pass any custom waveform via `input_signal=...` (such as a chirp, sine, PRBS, or `.dat` array) to run a general open-loop experiment on Arduino or NI-DAQ.

Connect `D3` through a 2 kΩ resistor to `A0` and connect a 22 µF capacitor from `A0` to Arduino GND. To use another PWM pin, such as `D9`, update `ao_channels` accordingly.
The nominal time constant is $RC = 44$ ms. The Arduino acquires every 2 ms so the transient is visible. The first cell fits a first-order response using the step time confirmed by the Arduino, and the second cell demonstrates a custom chirp waveform.

Each run saves `time.dat`, `input.dat`, `output.dat`, and `timing.json` in a timestamped folder (`step_response_…` for a step or `open_loop_experiment_…` for other waveforms).

Set `board` to `"arduino"` or `"nidaq"`. Arduino needs the PYDAQ firmware (**Tools → Hardware Setup** in `pydaq.gui()`) and its serial port (`COM3`, `/dev/ttyACM0`, `/dev/ttyUSB0`). NI-DAQ needs the NI-DAQmx driver and the device name shown in NI MAX (`Dev1`).

Set `PYDAQ_ARDUINO_PORT` or edit the port in the first code cell to match your Arduino.

Guides: [Arduino](https://pydaq.org/open_loop_experiment_arduino/) · [NI-DAQ](https://pydaq.org/open_loop_experiment_nidaq/)

```python
from os import getenv

import numpy as np
from scipy.optimize import curve_fit
from pydaq.open_loop_experiment import OpenLoopExperiment

board = "arduino"  # or "nidaq"
port = getenv("PYDAQ_ARDUINO_PORT", "COM3")
step = dict(step_min=0.0, step_max=5.0, plot_mode="end")

if board == "arduino":
    rc = 2_000 * 22e-6
    s = OpenLoopExperiment(com=port, ai_channels=["A0"], ao_channels=["D3"],
                           ts=0.002, session_duration=0.6, step_time=0.1, **step)
    s.calculate_pid = False
    s.open_loop_experiment_arduino()

    if not s.timing or not s.timing.valid or len(s.timing.events) < 2:
        raise RuntimeError("The Arduino did not record a complete and confirmed step.")
    applied_at = s.timing.events[-1][1] / 1e6
    elapsed = np.asarray(s.time_var["A0"]) - applied_at
    voltage = np.asarray(s.output["A0"])
    baseline = voltage[elapsed < 0].mean()
    after_step = elapsed >= 0

    def rc_response(t, gain, tau):
        return baseline + gain * 5.0 * (-np.expm1(-t / tau))

    (gain, tau), _ = curve_fit(rc_response, elapsed[after_step], voltage[after_step],
                               p0=(1.0, rc), bounds=([0.0, 0.0], [np.inf, np.inf]))
    print(f"DC gain = {gain:.3f} V/V, time constant = {tau * 1e3:.1f} ms (nominal {rc * 1e3:.0f} ms)")
else:
    s = OpenLoopExperiment(device="Dev1", ai_channels=["ai0"], ao_channels=["ao0"], terminal="Diff",
                           ts=0.2, session_duration=15.0, step_time=3.0, **step)
    s.calculate_pid = True
    s.sintony_type = "PID"
    s.open_loop_experiment_nidaq()
```

![Output figure 1 from Open Loop Experiment](../img/notebooks/example_open_loop_experiment_01.png)

```text

[PYDAQ] Running Step Response...

[PYDAQ] Thread finished. Total time: 0.61567s | Cycles processed: 301 | Avg per cycle: 0.00205s

[PYDAQ] Data saved to ~/Área de trabalho/step_response_2026-12-25_21-29-32 ...
DC gain = 0.997 V/V, time constant = 45.9 ms (nominal 44 ms)
```

The RC has very little dead time relative to its time constant. Ziegler–Nichols reaction-curve tuning is unsuitable on this bench. `example_pid_control.ipynb` uses a model-based PI design. In NI-DAQ mode, the original tuning example keeps the gains in `s.pid_parameters` when it can estimate them.

## Custom waveform stimulus

Pass `input_signal` to `OpenLoopExperiment` to apply any predefined or custom waveform (for example, a chirp generated with `pydaq.utils.excitation.generate_excitation`) while recording the plant output simultaneously.

```python
from pydaq.utils.excitation import generate_excitation

if board == "arduino":
    ts_wave = 0.005
    duration_wave = 1.0
    n_samples = int(round(duration_wave / ts_wave)) + 1
    chirp = generate_excitation("chirp", n_samples, ts_wave, start=0.5, end=10.0,
                                sweep="linear", duration=duration_wave,
                                amplitude=2.0, bias=2.5).values
    exp = OpenLoopExperiment(com=port, ai_channels=["A0"], ao_channels=["D3"],
                             ts=ts_wave, session_duration=duration_wave,
                             input_signal=chirp, plot_mode="end")
    exp.open_loop_experiment_arduino()
else:
    ts_wave = 0.05
    duration_wave = 4.0
    n_samples = int(round(duration_wave / ts_wave)) + 1
    chirp = generate_excitation("chirp", n_samples, ts_wave, start=0.2, end=2.0,
                                sweep="linear", duration=duration_wave,
                                amplitude=2.0, bias=2.5).values
    exp = OpenLoopExperiment(device="Dev1", ai_channels=["ai0"], ao_channels=["ao0"],
                             terminal="Diff", ts=ts_wave, session_duration=duration_wave,
                             input_signal=chirp, plot_mode="end")
    exp.open_loop_experiment_nidaq()
```

![Output figure 2 from Open Loop Experiment](../img/notebooks/example_open_loop_experiment_02.png)

```text

[PYDAQ] Running Step Response...

[PYDAQ] Thread finished. Total time: 1.00470s | Cycles processed: 200 | Avg per cycle: 0.00502s

[PYDAQ] Data saved to ~/Área de trabalho/open_loop_experiment_2026-12-25_21-29-35 ...
```
