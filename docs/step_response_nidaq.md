---
title: Step Response with NI-DAQ
description: Configure a step input and acquire a measured response using NI-DAQ channels
  and the PYDAQ interface.
---

# Step Response with NI-DAQ boards

**Before you start:** [Configure NI-DAQ](getting_started/nidaq.md). Physical acquisition or output requires a connected device.

**NOTE 1**: before working with PYDAQ, device driver should be installed and working correctly as a DAQ (Data
Acquisition) device

## Step Response using Graphical User Interface (GUI)

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **Step Response** in the left rail, choose **NI-DAQ** in the device family list at the top and select the device.

![Step Response NI-DAQ — interface preview](img/step_response_nidaq_gui.png)

- **Signal routing**: input and output channels, terminal configuration, step time, initial and final voltage, and **Estimate PID parameters** (P, PI or PID).
- **Sampling**: sample period and session duration.
- **Output**: plot option and the folder for saved data.

A preview below the form draws the requested step. Select **Step Response** in the footer to start; it stays disabled while the step time is not shorter than the session duration or the initial and final voltages are equal.

**NOTE 2:** The standard Step Response supports arbitrary MIMO (Multiple-Input Multiple-Output) configurations (e.g., selecting 2 inputs and 1 output). However, if **Estimate PID parameters** is enabled, the system requires a strictly Single-Input Single-Output (SISO) configuration (exactly 1 AI and 1 AO channel).

## Step Response using command line

It will be presented how to use StepResponse (and step_response_nidaq) to
perform a step response experiment using an NI-DAQ board.

First, import the library and define the parameters:

```python
# Importing PYDAQ
from pydaq.step_response import StepResponse

# Defining parameters
device_name = "Dev1"
ao_channel_used = ['ao0']
ai_channel_used = ['ai0']
sample_period_in_seconds = 1
session_duration_in_seconds = 10.0
step_time_in_seconds = 3.0
step_min_in_volts = 0
step_max_in_volts = 5
terminal_configuration = 'Diff'
will_plot = "realtime" # Can be realtime, end or no
```

Then, instantiate a class with defined parameters and run the experiment

```python
# Class StepResponse
s = StepResponse(device=device_name,
                 ao_channels=ao_channel_used,
                 ai_channels=ai_channel_used,
                 ts=sample_period_in_seconds,
                 session_duration=session_duration_in_seconds,
                 step_time=step_time_in_seconds,
                 step_min=step_min_in_volts,
                 step_max=step_max_in_volts,
                 terminal=terminal_configuration,
                 plot_mode=will_plot)

# Method step_response_nidaq
s.step_response_nidaq()
```

If you choose to plot, the applied step and the measured response appear on screen, as shown below:

![Step Response nidaq](img/step_response_nidaq.png)

The following recording shows the experiment:

<figure class="demo-media"><video controls preload="none" poster="/img/step_response_nidaq.png" aria-label="Step Response with NI-DAQ — illustrative walkthrough"><source src="/img/stepresponse_nidaq.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Step Response with NI-DAQ — illustrative walkthrough. <a href="/img/stepresponse_nidaq.mp4">Download video</a></figcaption></figure>

## Expected results

The input step and measured output are plotted against time. Inspect the transient, final value and sampling interval before estimating controller parameters.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)

## Recording times

Buffered output uses the AI sample clock. `input_time.dat` records scheduled output edges in seconds. With on-demand output it records host write completion. A hardware input clock combined with software output leaves the physical transition uncertain. PYDAQ records the planned step and skips automatic tuning in this case. Inspect `paired` and `output_source` in `timing.json`. See [NI timestamps](get_data_nidaq.md#reading-ni-timestamps).
