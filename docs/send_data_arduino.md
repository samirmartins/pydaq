---
title: Signal Generation with Arduino
description: Send built-in or user-defined signals through Arduino PWM outputs using
  the graphical interface or Python workflow.
---

# Signal Generation with Arduino Boards { #sending-data-with-arduino-boards }

**Before you start:** [Configure Arduino and upload the firmware](getting_started/arduino.md). Physical acquisition or output requires a connected device.

**Note:** Signal Generation automatically filters the output selector to the detected board's PWM-capable pins (for example, `D3`, `D5`, `D6`, `D9`, `D10`, `D11` on Uno; `D2`–`D13` and `D44`–`D46` on Mega). `D0` and `D1` stay reserved for the USB serial link.

**Note:** Voltage values in `[0, 5] V` are mapped to 8-bit PWM (`0–255`), supporting both continuous waveforms (with an external RC filter) and fast digital `0 V` / `5 V` switching.

## Signal Generation using Graphical User Interface (GUI) { #sending-data-using-graphical-user-interface-gui }

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **Signal Generation** in the left rail, choose **Arduino** in the device family list at the top and select the serial port.

![Signal Generation Arduino — interface preview](img/send_data_arduino_gui.png)

- **Signal routing**: board-filtered PWM output pins and **Signal source** (`Data file`, `Step`, `Sine`, `Square`, `Chirp`, `PRBS`, or `Multisine`).
- **Sampling**: sample period and session duration (in built-in waveform modes).
- **Signal parameters**: plot option, **Save time.dat**, **Configure…** (for built-in waveforms) or `.dat` file selection. A live preview draws the exact waveform (with Voltage and PWM `0–255` range) before starting, and the footer button stays disabled if the file is missing or its columns do not match the selected outputs.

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

**On the PYDAQ test bench** (Arduino Mega, `D3` → 2 kΩ → `A0` with 22 µF to ground, τ ≈ 44 ms): a 1 Hz PWM sine wave at 10 ms (`200` samples) had 200 of 200 output changes confirmed by the board with zero gaps.

Signal Generation saves `time.dat`, `data.dat`, and `timing.json` inside a timestamped `signal_generation_YYYY-MM-DD_HH-MM-SS/` folder. Clear **Save time.dat** to skip saving. In Python, set `path` to an existing output directory or use `save=False` to disable saving.

For fast generation on `D2`–`D13`, upload the latest firmware in **Hardware Setup** to enable [Timer1 scheduling](arduino_firmware.md#scheduled-output-and-feedback). Both G2 and S1 timestamp completed writes on the board. Firmware without either scheduler uses host write completion. Read `output_source`, `time_var`, and `sent_data_history` on the Python object.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
