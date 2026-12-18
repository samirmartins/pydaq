---
title: Data Acquisition with Arduino
description: Configure Arduino analog channels, sample period and session duration
  to acquire, plot and save measurements.
---

# Data Acquisition with Arduino

**Before you start:** [Configure Arduino and upload the firmware](getting_started/arduino.md). Physical acquisition or output requires a connected device.

**Note:** the firmware reads up to 6 inputs at once, from `A0` to the last input of the board (`A15` on a Mega). Channels are chosen in the interface or in Python; the sketch never needs editing.

**Note:** PYDAQ is programmed to use 10 bits as an ADC resolution, and 0 V and 5 V as the input range.
To change this, set these attributes on the object (`g` in the example below) before starting:

```python
g.arduino_ai_bits = 10
g.ard_ai_max = 5
g.ard_ai_min = 0
```

## Data Acquisition using Graphical User Interface (GUI)

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

PYDAQ opens on **Data Acquisition**. Choose **Arduino** in the device family list at the top and select the serial port (use **Refresh** if it is missing).

![Data Acquisition Arduino — interface preview](img/get_data_arduino.png)

- **Analog inputs**: up to 6 channels to read (`A0` to `A15`; use the ones your board has).
- **Sampling**: sample period, session duration and the optional **Digital filter**. Selecting the filter again reopens its editor with the design last applied, and the session summary names that design (type, window or family, response, order and cutoff).
- **Output**: plot in real time, at the end or not at all, and the folder for saved data.

The panel on the right summarizes the session. **Start acquisition** in the footer is enabled once the settings are valid.

## Data Acquisition using command line

Use GetData (method `get_data_arduino`) to acquire signal using an Arduino board.

First, import the library and define the parameters:

```python
# Importing PYDAQ
from pydaq.get_data import GetData

# Defining parameters
sample_period_in_seconds = 1
session_duration_in_seconds = 10.0
com_port_arduino = 'COM3'
channels_used = ['A0', 'A1']
save_data = True
will_plot = "no" # Can be realtime, end or no
```

Then, instantiate a class with defined parameters and get the data

```python
# Class GetData
g = GetData(com=com_port_arduino,
            ts=sample_period_in_seconds,
            channels=channels_used,
            session_duration=session_duration_in_seconds,
            save=save_data,
            plot_mode=will_plot)

# Method get_data_arduino
g.get_data_arduino()
```

**Note:** Data is saved to the Desktop by default. To change the output directory, set `g.path = "path/to/directory"`.

## Presenting acquired data

To show acquired data, type:

```python
print(f"First 10 values of time (Channel A0): \n {g.time_var['A0'][0:10]}")
print(f"\nFirst 10 values of data (Channel A0): \n {g.data['A0'][0:10]}")
```

If you choose to plot you can see acquired data on screen, as shown below. In this recording, from the PYDAQ test bench, `A0` reads an RC circuit (`D9` → 2 kΩ → `A0`, 22 µF to ground) while a separate script varied the PWM duty cycle on `D9` as a 10-second sine, and `A1` reads a 3.3 V supply. The sample period was 0.3 s for 30 s.

![Acquired data arduino: A0 follows a sine between 0.5 V and 4.5 V, A1 stays at 3.3 V](img/acquired_data_arduino_rc.png)

The toolbar above every plot resets the view, shows a crosshair with the coordinates under the cursor and saves the plot as PNG. During a real-time plot, **Full**, **Last 10 s** and **Last 30 s** choose how much of the session stays in view, and the status bar shows the samples received, the measured sample period and the gaps between them.

Data will also be saved as depicted below:

![Data: first rows of time.dat and data.dat from the same recording](img/data_arduino_rc.png)

The following recording shows the experiment:

<figure class="demo-media"><video controls preload="none" poster="/img/acquired_data_arduino_rc.png" aria-label="Data Acquisition with Arduino — recorded walkthrough"><source src="/img/getdata_arduino.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Data Acquisition with Arduino — recorded walkthrough. <a href="/img/getdata_arduino.mp4">Download video</a></figcaption></figure>

## Expected results

The selected input channels contain time-stamped measurements. Check the voltage units, sampling period and recorded file when saving is enabled.

**On the PYDAQ test bench** (Arduino Mega, `D9` → 2 kΩ → `A0` with 22 µF to ground, τ ≈ 46 ms): 3,000 of 3,000 samples at 1 ms were valid, and a 3.3 V input read 3.356 V with a 3.8 mV standard deviation.

Each column of `time.dat` belongs to the same channel in `data.dat`. Check the [board clock and sample quality](arduino_firmware.md#reading-a-recording) before estimating a sample rate.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
