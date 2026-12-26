---
title: Data Acquisition with NI-DAQ
description: Select NI-DAQ input channels and terminal configuration to acquire, visualize
  and save experimental data.
---

# Data Acquisition with NI-DAQ Boards

**Before you start:** [Install NI-DAQmx and configure the device](getting_started/nidaq.md). Physical acquisition or output requires a connected device.

## Data Acquisition using Graphical User Interface (GUI)

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

PYDAQ opens on **Data Acquisition**. Choose **NI-DAQ** in the device family list at the top and select the device (use **Refresh** if it is missing).

![Data Acquisition NI-DAQ - interface preview](img/data_acquisition_nidaq.png)

- **Analog inputs**: channels and terminal configuration (Differential, RSE or NRSE). The channel list offers only the inputs that the driver accepts in the selected configuration: a USB-6453 offers 16 inputs in Diff and 32 in RSE or NRSE. Changing the configuration keeps the inputs that still apply and names the removed ones in the selector tooltip.
- **Sampling**: sample period, session duration and the optional **Digital filter**. Selecting the filter again reopens its editor with the design last applied, and the session summary names that design (type, window or family, response, order and cutoff).
- **Output**: plot in real time, at the end or not at all, and the folder for saved data.

The panel on the right summarizes the session. **Start acquisition** in the footer is enabled once the settings are valid.

## Data Acquisition using command line

Use `DataAcquisition` (method `data_acquisition_nidaq`) to acquire signals using an NI-DAQ board.

Firstly, import the library and define the parameters:

```python
# Importing PYDAQ
from pydaq.data_acquisition import DataAcquisition

# Defining parameters
device_name = "Dev1"
channels_used = ['ai0','ai2']
terminal_configuration = 'Diff'
sample_period_in_seconds = 1
session_duration_in_seconds = 10.0
save_data = True
will_plot = "no" # Can be realtime, end or no
```

Then, instantiate a class with the defined parameters and get the data

```python
# Class DataAcquisition
g = DataAcquisition(
    device=device_name,
    channels=channels_used,
    terminal=terminal_configuration,
    ts=sample_period_in_seconds,
    session_duration=session_duration_in_seconds,
    save=save_data,
    plot_mode=will_plot
)

# Method data_acquisition_nidaq
g.data_acquisition_nidaq()
```

**Note:** Data is saved to the Desktop by default. To change the output directory, set `g.path = "path/to/directory"`.

## Presenting the acquired data

To show acquired data, type:

```python
print(f"First 10 values of time (Channel Ai0): \n {g.time_var['ai0'][0:10]}")
print(f"\nFirst 10 values of data (Channel Ai0): \n {g.data['ai0'][0:10]}")
```

If you choose to plot, you can see acquired data on screen, as shown below:

![Acquired data plot](img/acquired_data_arduino_rc.png)

*Recorded with an Arduino board; the NI-DAQ interface workflow is identical apart from device and channel selection.*

The toolbar above every plot resets the view, shows a crosshair with the coordinates under the cursor and saves the plot as PNG. During a real-time plot, **Full**, **Last 10 s** and **Last 30 s** choose how much of the session stays in view, and the status bar shows the samples received, the measured sample period and the gaps between them.

Data will also be saved as depicted below (inside a timestamped `data_acquisition_YYYY-MM-DD_HH-MM-SS/` folder alongside `timing.json`):

![First rows of time.dat and data.dat saved by PYDAQ](img/data_arduino_rc.png)

The following recording shows the experiment:

![Data Acquisition live desktop recording](img/demos/data_acquisition.gif)

*Recorded with an Arduino board; the NI-DAQ interface workflow is identical apart from device and channel selection.*

## Expected results

The selected input channels contain time-stamped measurements. Check the voltage units, sampling period and recorded file when saving is enabled.

## Reading NI timestamps

Each row of `time.dat` corresponds to the same row in `data.dat` and, when available, `data_filtered.dat`. Times are in seconds. Columns follow task channel order.

For buffered reads, PYDAQ divides the DAQmx scan position by the effective sample rate. Scan zero is the origin. On multiplexed inputs, the conversion clock adds a channel offset. For example, at 50 kHz the second channel follows the first by 20 µs. USB delivery delays affect when Python receives the block. For on-demand reads, all channels in a read share the host read completion time.

Check `timing.json` alongside the recording.

- `source`, `simulated`, `requested_s` and `rate_hz` identify the clock, DAQmx device mode, requested period and effective hardware rate. A null rate indicates host timing.
- `channel_interval_s` gives the spacing between channels. Zero means simultaneous sampling. A null value means only scan or host time is available.
- `dropped` counts skipped scan positions. A driver error may interrupt acquisition without revealing the number of lost samples. Check `error`, `complete` and `valid` together.
- `intervals_s` describes successive scan or host times. `host_overruns` counts missed host deadlines. A valid sequence can include pauses or late host cycles.

### Feedback clocks

The controller checks device capabilities and tests the selected configuration before feedback. Check `strategy` in `timing.json` for each session or phase.

| Mode | Measurement | Output |
| --- | --- | --- |
| A | Hardware-timed single point | Falling edge of the shared clock, only after three zero-output trials confirm one generation in each cycle without regeneration |
| B | Continuous DAQmx clock | On-demand write after calculation, or before the next scan for staged excitation |
| C | Host read completion | Host write completion |

A and B use scan positions and the effective rate. The first scan is zero for feedback. For excitation the first scan is placed one period after the phase origin to include the preceding write. After a pause, the new segment uses the host clock to estimate the gap. A gap, a queued newer reading or a missed feedback deadline interrupts clocked operation. Hardware with grouped delivery may select C before the experiment.

For A and B, control times estimate the instant of the host observation relative to each received scan. They add the elapsed host time from scan receipt to generation confirmation (A) or write completion (B) to the reconstructed scan time. This excludes unknown input transport delay. The first excitation write uses elapsed host time from phase start. These observations cannot establish physical switching time. `host_fields` labels the independent monotonic `host_events` records. Use differences within one clock domain. The phase of an electrical edge requires a separate measurement.

The simulator exercises configuration and file alignment. Physical latency, oscillator error and analog settling require measurements on the target device.

## Next steps

- [Output files and column order](experiment_output_files.md#data-acquisition)
- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
