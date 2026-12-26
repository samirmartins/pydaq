---
title: Signal Generation with NI-DAQ
description: Configure NI-DAQ output channels and sample period to send user-defined
  signals from PYDAQ.
---

# Signal Generation with NI-DAQ Boards { #sending-data-with-ni-daq-boards }

**Before you start:** [Install NI-DAQmx and configure the device](getting_started/nidaq.md). Physical acquisition or output requires a connected device.

## Signal Generation using Graphical User Interface (GUI) { #sending-data-using-graphical-user-interface-gui }

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **Signal Generation** in the left rail, choose **NI-DAQ** in the device family list at the top and select the device.

![Signal Generation NI-DAQ - interface preview](img/signal_generation_nidaq_gui.png)

- **Signal routing**: analog output channels, **Signal source** (`Data file`, `Step`, `Sine`, `Square`, `Chirp`, `PRBS`, or `Multisine`), and the minimum and maximum voltage.
- **Sampling**: sample period and session duration (in built-in waveform modes).
- **Signal parameters**: plot option, **Save time.dat**, **Configure…** (for built-in waveforms) or `.dat` file selection. A live preview draws the waveform before starting, and Signal Generation stays disabled while the file is missing, unreadable, out of range, or mismatched with the selected output count.

Select **Signal Generation** in the footer to start.

## Signal Generation using command line { #sending-data-using-command-line }

Use `SignalGeneration` (method `signal_generation_nidaq`) to send a signal using an NI-DAQ board.

First, import the library and define the parameters:

```python
# Importing PYDAQ
from pydaq.signal_generation import SignalGeneration

# Defining parameters
device_name = "Dev1"
channel_used = ['ao0','ao1']
sample_period_in_seconds = 1
data = [1, 2, 3, 4, 1, 2, 3, 4, 1, 2, 3, 4]  # It can be either a list or a numpy array
ao_min = 0  # Minimum allowed analog output value
ao_max = 5  # Maximum allowed analog output value
will_plot = "realtime" # Can be realtime, end or no
```

Then, instantiate a class with defined parameters and send the data

```python
# Class SignalGeneration
s = SignalGeneration(
    data=data,
    device=device_name,
    channels=channel_used,
    ts=sample_period_in_seconds,
    ao_min=ao_min,
    ao_max=ao_max,
    plot_mode=will_plot
)

# Method signal_generation_nidaq
s.signal_generation_nidaq()
```

If you choose to plot, the generated signal appears on screen, as shown below:

![Generated signal plot](img/sending_data_arduino.png)

*Recorded with an Arduino board; the NI-DAQ interface workflow is identical apart from device and channel selection.*

The following recording shows the experiment:

![Signal Generation live desktop recording](img/demos/signal_generation.gif)

*Recorded with an Arduino board; the NI-DAQ interface workflow is identical apart from device and channel selection.*

## Expected results

The selected outputs follow the generated commands; confirm the actual signal with a measurement instrument and respect the device limits.

## Recording times

The plot, `time_var` and `time.dat` use the generated sample count and effective output rate for buffered generation. Software-paced output uses host write completion. See [NI timestamps](data_acquisition_nidaq.md#reading-ni-timestamps).

The GUI saves `time.dat` and `timing.json` inside a timestamped `signal_generation_YYYY-MM-DD_HH-MM-SS/` folder. Clear **Save time.dat** to skip saving. In Python, set `path` to an existing output directory or use `save=False` to disable saving.

## Next steps

- [Output files and column order](experiment_output_files.md#signal-generation)
- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
