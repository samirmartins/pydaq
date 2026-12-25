---
title: Open-Loop Experiment (Step Response) with NI-DAQ
description: Configure a step or custom stimulus waveform and acquire the measured
  response using NI-DAQ channels and the PYDAQ interface.
---

# Open-Loop Experiment with NI-DAQ boards { #step-response-with-ni-daq-boards }

**Before you start:** [Install NI-DAQmx and configure the device](getting_started/nidaq.md). Physical acquisition or output requires a connected device.

## Open-Loop Experiment using Graphical User Interface (GUI) { #step-response-using-graphical-user-interface-gui }

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **Open-Loop Experiment** in the left rail, choose **NI-DAQ** in the device family list at the top, and select the device.

![Open-Loop Experiment NI-DAQ — interface preview](img/step_response_nidaq_gui.png)

- **Signal routing**: input and output channels, terminal configuration, **Input signal** (`Step`, `Sine`, `Square`, `Chirp`, `PRBS`, `Multisine`, or `Data file`), initial and final voltage, and **Estimate PID parameters** (P, PI, or PID, available for SISO steps).
- **Sampling**: sample period, session duration, and step time (in **Step** mode).
- **Output**: plot option and the destination folder. Each run saves `time.dat`, `input.dat`, `output.dat`, and `timing.json` inside a timestamped `step_response_YYYY-MM-DD_HH-MM-SS/` folder.

A live preview below the form draws the requested step or custom waveform. Select **Open-Loop Experiment** in the footer to start.

**Note:** Open-Loop Experiment supports arbitrary MIMO (Multiple-Input Multiple-Output) configurations (e.g., selecting 2 inputs and 1 output). However, when **Estimate PID parameters** is enabled in **Step** mode, the system requires a strictly Single-Input Single-Output (SISO) configuration (exactly 1 AI and 1 AO channel).

## Open-Loop Experiment using command line { #step-response-using-command-line }

Use `OpenLoopExperiment` (alias of `StepResponse`, method `step_response_nidaq`) to run a step response or custom-waveform open-loop experiment on an NI-DAQ board.

First, import the library and define the parameters:

```python
# Importing PYDAQ
from pydaq.step_response import OpenLoopExperiment

# Defining parameters
device_name = "Dev1"
ao_channel_used = ['ao0']
ai_channel_used = ['ai0']
sample_period_in_seconds = 0.05
session_duration_in_seconds = 10.0
step_time_in_seconds = 2.0
step_min_in_volts = 0
step_max_in_volts = 5
terminal_configuration = 'Diff'
will_plot = "realtime"  # Can be realtime, end or no
```

Then instantiate the class and run the experiment (pass `input_signal=...` to drive a custom waveform instead of a step):

```python
# Class OpenLoopExperiment (alias of StepResponse)
s = OpenLoopExperiment(
    device=device_name,
    ao_channels=ao_channel_used,
    ai_channels=ai_channel_used,
    ts=sample_period_in_seconds,
    session_duration=session_duration_in_seconds,
    step_time=step_time_in_seconds,
    step_min=step_min_in_volts,
    step_max=step_max_in_volts,
    terminal=terminal_configuration,
    plot_mode=will_plot,
)

# Method step_response_nidaq
s.step_response_nidaq()
```

The plot shows the applied step and the measured response. This example uses an RC circuit measured with an Arduino.

![A 0 to 5 V step and the measured RC circuit response](img/step_response_nidaq.png)

The following recording shows the experiment:

<figure class="demo-media"><video controls preload="none" poster="/img/step_response_nidaq_gui.png" aria-label="Open-Loop Experiment with NI-DAQ — illustrative walkthrough"><source src="/img/stepresponse_nidaq.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Open-Loop Experiment with NI-DAQ — illustrative walkthrough. <a href="/img/stepresponse_nidaq.mp4">Download video</a></figcaption></figure>

## Expected results

The input step and measured output are plotted against time. Inspect the transient, final value and sampling interval before estimating controller parameters.

## Recording times

The `step_time_s` field in `timing.json` records the transition in seconds. PYDAQ uses a shared hardware sample clock for buffered input and output. If shared timing is unavailable, both operations run on demand and PYDAQ records the completion of each read and the step write on the same host clock. The write completion time is a software observation of the transition. Inspect `paired`, `source` and `output_source` in `timing.json`. See [NI timestamps](data_acquisition_nidaq.md#reading-ni-timestamps).

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
