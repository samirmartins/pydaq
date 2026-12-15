---
title: Step response with Arduino
description: Run an Arduino step-response experiment, inspect the measured output
  and save the discrete-time data.
---

# Step response with Arduino boards

**Before you start:** [Configure Arduino](getting_started/arduino.md). Physical acquisition or output requires a connected device.

**NOTE 1**: before using PYDAQ with an Arduino board, make sure the board is recognized by your operating system as a USB/serial device. If the COM port does not appear in PYDAQ, install the required USB driver for your board, such as the Arduino IDE drivers or the CH340/CH341 driver for compatible boards, and reconnect the device.

**NOTE 2**: to acquire/send data with an Arduino board, the unified firmware provided here (located
at [arduino_code](https://github.com/samirmartins/pydaq/tree/main/pydaq/arduino_code)) must be uploaded to the Arduino first. Starting from v0.0.7, this single firmware supports multi-channel acquisition (A0 to A5) and sending (D0 to D13) simultaneously via serial CSV communication. There is no need to modify the .ino code to change ports; channel selection is now handled entirely within your Python script or GUI.

**NOTE 3**: since digital output ports are used, the output will be
0V for step minimum and 5V for step maximum.

## Step Response using Graphical User Interface (GUI)

Using GUI for step response is really straightforward and require only
two lines of code:

```python
from pydaq.pydaq_global import PydaqGui

# Launch the interface
PydaqGui()
```

After this command, the graphical user interface screen will show up, where the
user should select the Arduino option and go to the Step Response tab,
to be able to define parameters and start to acquire data.

![Step response arduino gui](img/step_response_arduino_gui.png)

The user is now able to select desired Arduino and sample period, as well as
the session duration and the time when the step will be on.
Also, the user will determine whether the data will be plotted or saved.

Additionally, the user can choose to **Calculate PID** tuning parameters (P, PI, or PID) based on the step response curve.

**NOTE 4:** The standard Step Response supports arbitrary MIMO (Multiple-Input Multiple-Output) configurations (e.g., selecting 2 inputs and 1 output). However, if the **Calculate PID** option is enabled, the system requires a strictly Single-Input Single-Output (SISO) configuration (exactly 1 AI and 1 AO channel).

## Step Response using command line

It will be presented how to use StepResponse (and step_response_arduino) to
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


Then, instantiate a class with defined parameters and send the data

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

If you choose to plot you can see the data sent on screen, as shown below:

![Step response arduino](img/step_response_arduino.png)

The following recording shows the experiment:

<figure class="demo-media"><video controls preload="none" poster="/img/step_response_arduino.png" aria-label="Step response with Arduino — recorded demonstration"><source src="/img/stepresponse_arduino.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Step response with Arduino — recorded demonstration. <a href="/img/stepresponse_arduino.gif">Legacy animated preview</a> · <a href="/img/stepresponse_arduino.mp4">Download video</a></figcaption></figure>

## Expected results

The input step and measured output are plotted against time. Inspect the transient, final value and sampling interval before estimating controller parameters.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
