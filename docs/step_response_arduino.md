---
title: Step Response with Arduino
description: Run an Arduino step-response experiment, inspect the measured output
  and save the discrete-time data.
---

# Step Response with Arduino boards

**Before you start:** [Configure Arduino and upload the firmware](getting_started/arduino.md). Physical acquisition or output requires a connected device.

**Note:** the firmware reads up to 6 inputs at once (`A0` to the last input of the board, `A15` on a Mega) and drives `D2` to the last pin. `D0` and `D1` stay reserved for the USB serial link.

**Note:** the step levels are applied as PWM, so any value between 0 V and 5 V can be used. An RC filter on the output turns the PWM into a steady voltage.

## Step Response using Graphical User Interface (GUI)

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **Step Response** in the left rail, choose **Arduino** in the device family list at the top and select the serial port.

![Step Response Arduino — interface preview](img/step_response_arduino_gui.png)

- **Signal routing**: input channels, output pins, step time and **Estimate PID parameters** (P, PI or PID).
- **Sampling**: sample period and session duration.
- **ADC profile · PYDAQ4**: **Maximum precision** is the default. **Maximum performance** uses a faster ADC clock and may reduce effective resolution. The active profile is recorded in `timing.json`. Check the [benchmark](benchmarking.md) for this profile and the [PWM pin limits](arduino_firmware.md#sampling-limits).
- **Output**: plot option and the folder for saved data.

A preview below the form draws the requested 0 to 5 V step. Select **Step Response** in the footer to start; it stays disabled while the step time is not shorter than the session duration.

**Note:** The standard Step Response supports arbitrary MIMO (Multiple-Input Multiple-Output) configurations (e.g., selecting 2 inputs and 1 output). However, if **Estimate PID parameters** is enabled, the system requires a strictly Single-Input Single-Output (SISO) configuration (exactly 1 AI and 1 AO channel).

## Step Response using command line

Use StepResponse (method `step_response_arduino`) to
perform a step response experiment using an Arduino board.

First, import the library and define the parameters:

```python
# Importing PYDAQ
from pydaq.step_response import StepResponse

# Defining parameters
sample_period_in_seconds = 1
session_duration_in_seconds = 10.0
step_time_in_seconds = 3.0
com_port_arduino = 'COM7'
ai_channels_used = ['A0', 'A1']
ao_channels_used = ['D3', 'D5']
will_plot = "end" # Can be realtime, end or no

```


Then, instantiate a class with defined parameters and run the experiment

```python
# Class StepResponse
s = StepResponse(com=com_port_arduino,
                 ts=sample_period_in_seconds,
                 ai_channels = ai_channels_used,
                 ao_channels = ao_channels_used,
                 session_duration=session_duration_in_seconds,
                 step_time=step_time_in_seconds,
                 plot_mode=will_plot
                 )

# Method step_response_arduino
s.step_response_arduino()
```

If you choose to plot, the applied step and the measured response appear on screen, as shown below:

![Step Response arduino](img/step_response_arduino.png)

The following recording shows the experiment:

<figure class="demo-media"><video controls preload="none" poster="/img/step_response_arduino.png" aria-label="Step Response with Arduino — recorded walkthrough"><source src="/img/stepresponse_arduino.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Step Response with Arduino — recorded walkthrough. <a href="/img/stepresponse_arduino.mp4">Download video</a></figcaption></figure>

## Expected results

The input step and measured output are plotted against time. Inspect the transient, final value and sampling interval before estimating controller parameters.

**On the PYDAQ test bench** (Arduino Mega, `D9` → 2 kΩ → `A0` with 22 µF to ground, τ ≈ 46 ms): the rising step gave τ = 46.6 ms and the falling step 46.3 ms.

The first saved output can occur after zero. Find the confirmed step instant in `output_events_us` in `timing.json`. Automatic tuning requires a confirmed transition and regular measurements.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
