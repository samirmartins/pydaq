---
title: Signal Generation with Arduino
description: Send user-defined signals through Arduino digital outputs using the graphical
  interface or Python acquisition workflow.
---

# Signal Generation with Arduino Boards { #sending-data-with-arduino-boards }

**Before you start:** [Configure Arduino and upload the firmware](getting_started/arduino.md). Physical acquisition or output requires a connected device.

**Note:** the firmware drives `D2` to the last pin of the board. `D0` and `D1` stay reserved for the USB serial link.

**Note:** since digital output ports are used, the output will be
0 V if data <= 2.5 and 5 V otherwise.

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

Use SendData (method `send_data_arduino`) to
send a signal using an Arduino board.

First, import the library and define the parameters:

```python
# Importing PYDAQ
from pydaq.send_data import SendData

# Defining parameters
sample_period_in_seconds = 1
data = [0, 0, 5, 5, 0, 0, 5, 5, 0, 0, 5, 5]  # It can be either a list or a numpy array
com_port_arduino = 'COM7'
channels = ['D2', 'D3']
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

If you choose to plot, the generated signal appears on screen, as shown below:

![Signal Generation arduino](img/sending_data_arduino.png)

The following recording shows the experiment:

<figure class="demo-media"><video controls preload="none" poster="/img/sending_data_arduino.png" aria-label="Signal Generation with Arduino — recorded walkthrough"><source src="/img/senddata_arduino.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Signal Generation with Arduino — recorded walkthrough. <a href="/img/senddata_arduino.mp4">Download video</a></figcaption></figure>

## Expected results

The selected outputs follow the generated commands; confirm the actual signal with a measurement instrument and respect the device limits.

**On the PYDAQ test bench** (Arduino Mega, `D9` → 2 kΩ → `A0` with 22 µF to ground, τ ≈ 46 ms): a square wave at 20 ms had 45 of 45 output changes confirmed by the board.

Signal Generation saves the output times in seconds. For fast generation on D2–D13, upload the latest firmware in **Hardware Setup** to enable [Timer1 scheduling](arduino_firmware.md#scheduled-output-and-feedback). You can request rates above 10 kHz. If the board misses a deadline or the queue runs dry, generation stops and only confirmed samples are saved. Both G2 and S1 timestamp completed writes on the board. Firmware without either scheduler uses host write completion. Read `output_source`, `time_var` and `sent_data_history` on the Python object.

The GUI saves `time.dat` in a sibling folder named after the signal file, with the suffix `_generation`. Clear **Save time.dat** to skip it. In Python, set `path` to an existing output directory or use `save=False` to disable saving.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
