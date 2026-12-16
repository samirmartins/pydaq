---
title: Signal generation with Arduino
description: Send user-defined signals through Arduino digital outputs using the graphical
  interface or Python acquisition workflow.
---

# Sending Data with Arduino Boards

**Before you start:** [Configure Arduino](getting_started/arduino.md). Physical acquisition or output requires a connected device.

**NOTE 1**: before using PYDAQ with an Arduino board, make sure the board is recognized by your operating system as a USB/serial device. If the COM port does not appear in PYDAQ, install the required USB driver for your board, such as the Arduino IDE drivers or the CH340/CH341 driver for compatible boards, and reconnect the device.

**NOTE 2**: to acquire/send data with an Arduino board, the unified firmware provided here (located
at [arduino_code](https://github.com/samirmartins/pydaq/tree/main/pydaq/arduino_code)) must be uploaded to the Arduino first. Starting from v0.0.7, this single firmware supports multi-channel acquisition (`A0` to `A5`) and output (`D2` to `D13`, with UART pins `D0` and `D1` protected; PWM on `D3`, `D5`, `D6`, `D9`, `D10`, `D11`) simultaneously via serial CSV communication. There is no need to modify the `.ino` code to change ports; channel selection is handled entirely within your Python script or GUI.

**NOTE 3**: since digital output ports are used, the output will be
0V if data < 2.5 and 5V otherwise.

## Sending Data using Graphical User Interface (GUI)

Using GUI to send data is really straightforward and require only
two lines of code:

```python
from pydaq.pydaq_global import PydaqGui

# Launch the interface
PydaqGui()
```

After this command, the graphical user interface screen will show up, where the
user should select the Arduino option and go to the Send Data tab,
to be able to define parameters and start to send the data.

![Send data arduino gui](img/send_data_arduino_gui.png)

The user is now able to select desired Arduino and sample period. Also,
the user will determine whether the data will or not be plotted. The data that
will be sent should be in the range (0-5V).

Data should be formatted as one data
per line and saved as a .dat file. After
configuration is done, the user only needs to click on **SEND DATA** button to start the process.

## Sending data using command line

It will be presented how to use SendData (and send_data_arduino) to
send a signal using an Arduino board.

First, import the library and define the parameters:

```python
# Importing PYDAQ
from pydaq.send_data import SendData

# Defining parameters
sample_period_in_seconds = 1
data = [0, 0, 5, 5, 0, 0, 5, 5, 0, 0, 5, 5]  # It can be either a list or a numpy array
com_port_arduino = 'COM7'
channels=['D2', 'D3'] # It can be either a list of strings or a list of integers (e.g., [2, 3])
will_plot = "realtime" # Can be realtime, end or no


```

Then, instantiate a class with defined parameters and send the data

```python
# Class SendData
s = SendData(data=data,
             com=com_port_arduino,
             channels=channels,
             ts=sample_period_in_seconds,
             plot_mode=will_plot)

# Method send_data_arduino()
s.send_data_arduino()

```

If you choose to plot you can see the data sent on screen, as shown below:

![Sending data arduino](img/sending_data_arduino.png)

The following recording shows the experiment:

<figure class="demo-media"><video controls preload="none" poster="/img/sending_data_arduino.png" aria-label="Signal generation with Arduino — recorded demonstration"><source src="/img/senddata_arduino.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Signal generation with Arduino — recorded demonstration. <a href="/img/senddata_arduino.mp4">Download video</a></figcaption></figure>

## Expected results

The selected outputs follow the generated commands; confirm the actual signal with a measurement instrument and respect the device limits.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
