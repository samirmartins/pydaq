---
title: Open-Loop Experiment (Step Response) with Arduino
description: Run an Arduino open-loop experiment with a step or custom waveform,
  inspect the measured output, and save the discrete-time data.
---

# Open-Loop Experiment with Arduino boards { #step-response-with-arduino-boards }

**Before you start:** [Configure Arduino and upload the firmware](getting_started/arduino.md). Physical acquisition or output requires a connected device.

**Note:** the firmware reads up to 6 inputs at once (`A0` to the last input of the board, `A15` on a Mega). In **Step** mode, all digital pins from `D2` to the board's last pin are available (`D0` and `D1` stay reserved for USB serial). When applying continuous waveforms (sine, chirp, multisine, or `.dat` files), PYDAQ automatically filters the output selector to the board's PWM-capable pins (for example, `D3`, `D5`, `D6`, `D9`, `D10`, `D11` on Uno; `D2`–`D13` and `D44`–`D46` on Mega).

**Note:** continuous waveform levels in `[0, 5] V` are applied as 8-bit PWM (`0–255`). An RC filter on the output smooths the PWM into a steady analog voltage.

## Open-Loop Experiment using Graphical User Interface (GUI) { #step-response-using-graphical-user-interface-gui }

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **Open-Loop Experiment** in the left rail, choose **Arduino** in the device family list at the top, and select the serial port.

![Open-Loop Experiment Arduino — interface preview](img/step_response_arduino_gui.png)

- **Signal routing**: input channels, output pins, **Input signal** (`Step`, `Sine`, `Square`, `Chirp`, `PRBS`, `Multisine`, or `Data file`), and **ADC profile · PYDAQ4**.
- **Sampling**: sample period, session duration, step time (in **Step** mode), and **Estimate PID parameters** (P, PI, or PID, available for SISO steps).
- **ADC profile · PYDAQ4**: **Maximum precision** is the default. **Maximum performance** uses a faster ADC clock and may reduce effective resolution. The active profile is recorded in `timing.json`. Check the [benchmark](benchmarking.md) for this profile and the [PWM pin limits](arduino_firmware.md#sampling-limits).
- **Output**: plot option and the destination folder. Each run saves `time.dat`, `input.dat`, `output.dat`, and `timing.json` inside a timestamped `step_response_YYYY-MM-DD_HH-MM-SS/` folder.

A live preview below the form draws the requested step or custom waveform (with both Voltage and PWM 0–255 scales). Select **Open-Loop Experiment** in the footer to start.

**Note:** Open-Loop Experiment supports arbitrary MIMO (Multiple-Input Multiple-Output) configurations (e.g., selecting 2 inputs and 1 output). However, when **Estimate PID parameters** is enabled in **Step** mode, the system requires a strictly Single-Input Single-Output (SISO) configuration (exactly 1 AI and 1 AO channel).

## Open-Loop Experiment using command line { #step-response-using-command-line }

Use `OpenLoopExperiment` (alias of `StepResponse`, method `step_response_arduino`) to run a step response or custom-waveform open-loop experiment on an Arduino board.

First, import the library and define the parameters:

```python
# Importing PYDAQ
from pydaq.step_response import OpenLoopExperiment

# Defining parameters
sample_period_in_seconds = 0.05
session_duration_in_seconds = 10.0
step_time_in_seconds = 2.0
com_port_arduino = 'COM7'
ai_channels_used = ['A0', 'A1']
ao_channels_used = ['D3', 'D5']
will_plot = "end"  # Can be realtime, end or no
```

Then instantiate the class and run the experiment (pass `input_signal=...` to drive a custom waveform instead of a step):

```python
# Class OpenLoopExperiment (alias of StepResponse)
s = OpenLoopExperiment(
    com=com_port_arduino,
    ts=sample_period_in_seconds,
    ai_channels=ai_channels_used,
    ao_channels=ao_channels_used,
    session_duration=session_duration_in_seconds,
    step_time=step_time_in_seconds,
    plot_mode=will_plot,
)

# Method step_response_arduino
s.step_response_arduino()
```

If you choose to plot, the applied stimulus and the measured response appear on screen, as shown below:

![Open-Loop Experiment Arduino step response](img/step_response_arduino.png)

The following recording shows the experiment:

<figure class="demo-media"><video controls preload="none" poster="/img/step_response_arduino.png" aria-label="Open-Loop Experiment with Arduino — recorded walkthrough"><source src="/img/stepresponse_arduino.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Open-Loop Experiment with Arduino — recorded walkthrough. <a href="/img/stepresponse_arduino.mp4">Download video</a></figcaption></figure>

## Expected results

The applied input and measured output are plotted against time. Inspect the transient, final value, and sampling interval before estimating controller parameters.

**On the PYDAQ test bench** (Arduino Mega, `D3` → 2 kΩ → `A0` with 22 µF to ground, nominal τ = 44 ms): the rising step gave DC gain = 0.997 V/V and τ = 46.1 ms.

The first saved output can occur after zero. Find the confirmed step instant in `output_events_us` in `timing.json`. Automatic tuning requires a confirmed transition and regular measurements.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
