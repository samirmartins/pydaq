---
title: Signal Generation with Arduino
description: Send user-defined signals through Arduino digital outputs using the graphical
  interface or Python acquisition workflow.
---

# Signal Generation with Arduino Boards { #sending-data-with-arduino-boards }

**Before you start:** [Configure Arduino](getting_started/arduino.md). Physical acquisition or output requires a connected device.

**NOTE 1**: before using PYDAQ with an Arduino board, make sure the board is recognized by your operating system as a USB/serial device. If the COM port does not appear in PYDAQ, install the required USB driver for your board, such as the Arduino IDE drivers or the CH340/CH341 driver for compatible boards, and reconnect the device.

**NOTE 2**: to acquire/send data with an Arduino board, the unified firmware provided here (located
at [arduino_code](https://github.com/samirmartins/pydaq/tree/main/pydaq/arduino_code)) must be uploaded to the Arduino first. Starting from v0.0.7, this single firmware supports multi-channel acquisition (up to 6 inputs at once, from `A0` to the last input of the board, `A15` on a Mega) and output (`D2` to the last pin of the board, with UART pins `D0` and `D1` protected; PWM on `D3`, `D5`, `D6`, `D9`, `D10`, `D11` of every board, plus the other PWM pins of the Mega and Leonardo) simultaneously via serial communication. There is no need to modify the `.ino` code to change ports; channel selection is handled entirely within your Python script or GUI.

**NOTE 3**: since digital output ports are used, the output will be
0V if data < 2.5 and 5V otherwise.

## Signal Generation using Graphical User Interface (GUI) { #sending-data-using-graphical-user-interface-gui }

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **Signal Generation** in the left rail, choose **Arduino** in the device family list at the top and select the serial port.

![Signal Generation Arduino — interface preview](img/send_data_arduino_gui.png)

- **Signal routing**: digital output pins (`D2` to `D53`; use the ones your board has).
- **Sampling**: sample period.
- **Signal file**: plot option and the `.dat` file, one value per line. Values above 2.5 V set the pin to 5 V; the others set it to 0 V. The workbench reads the file as soon as it is selected: the summary shows its samples, columns, duration (samples × sample period) and range, a preview draws the waveform, and Signal Generation stays disabled while the file is missing, unreadable, or has more than one column but not one column per selected output.

Select **Signal Generation** in the footer to start.

## Signal Generation using command line { #sending-data-using-command-line }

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

![Signal Generation arduino](img/sending_data_arduino.png)

The following recording shows the experiment:

<figure class="demo-media"><video controls preload="none" poster="/img/sending_data_arduino.png" aria-label="Signal Generation with Arduino — illustrative walkthrough"><source src="/img/senddata_arduino.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Signal Generation with Arduino — illustrative walkthrough. <a href="/img/senddata_arduino.mp4">Download video</a></figcaption></figure>

## Expected results

The selected outputs follow the generated commands; confirm the actual signal with a measurement instrument and respect the device limits.

Signal Generation writes outputs without acquiring ADC samples. It does not produce `time.dat`. The [S1 scheduler](arduino_firmware.md#scheduled-output-and-feedback) timestamps completed digital writes on the board. Older firmware uses host write completion. Read `output_source`, `time_var` and `sent_data_history` on the Python object.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
