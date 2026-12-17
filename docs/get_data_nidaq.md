---
title: Data Acquisition with NI-DAQ
description: Select NI-DAQ input channels and terminal configuration to acquire, visualize
  and save experimental data.
---

# Data Acquisition with NI-DAQ Boards

**Before you start:** [Configure NI-DAQ](getting_started/nidaq.md). Physical acquisition or output requires a connected device.

**NOTE**: before working with PYDAQ, device driver should be installed and working correctly as a DAQ (Data Acquisition)
device

## Data Acquisition using Graphical User Interface (GUI)

Using the GUI to acquire data requires only two lines of code:

```python
from pydaq.pydaq_global import PydaqGui

# Launch the interface
PydaqGui()
```

PYDAQ opens on **Data Acquisition**. Choose **NI-DAQ** in the device family list at the top and select the device (use **Refresh** if it is missing).

![Data Acquisition NI-DAQ — interface preview](img/get_data_nidaq.png)

- **Analog inputs**: channels and terminal configuration (Differential, RSE or NRSE).
- **Sampling**: sample period, session duration and the optional **Digital filter**.
- **Output**: plot in real time, at the end or not at all, and the folder for saved data.

The panel on the right summarizes the session. **Start acquisition** in the footer is enabled once the settings are valid.

## Data Acquisition using command line

It will be presented how to use GetData (and get_data_nidaq) to acquire signal using an NI-DAQ board.

Firstly, import the library and define the parameters:

```python
# Importing PYDAQ
from pydaq.get_data import GetData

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
# Class GetData
g = GetData(device=device_name,
            channels=channels_used,
            terminal=terminal_configuration,
            ts=sample_period_in_seconds,
            session_duration=session_duration_in_seconds,
            save=save_data,
            plot_mode=will_plot)

# Method get_data_nidaq
g.get_data_nidaq()
```

**NOTE**: Data is saved to the Desktop by default. To change the output directory, set `g.path = "path/to/directory"`.

## Presenting the acquired data

To show acquired data, type:

```python
print(f"First 10 values of time (Channel Ai0): \n {g.time_var['ai0'][0:10]}")
print(f"\nFirst 10 values of data (Channel Ai0): \n {g.data['ai0'][0:10]}")
```

If you choose to plot, you can see acquired data on screen, as shown below:

![Acquired data nidaq](img/acquired_data_nidaq.png)

Data will also be saved as depicted as shown below:

![Data](img/data.png)

The following recording shows the experiment:

<figure class="demo-media"><video controls preload="none" poster="/img/acquired_data_nidaq.png" aria-label="Data Acquisition with NI-DAQ — illustrative walkthrough"><source src="/img/getdata_nidaq.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Data Acquisition with NI-DAQ — illustrative walkthrough. <a href="/img/getdata_nidaq.mp4">Download video</a></figcaption></figure>

## Expected results

The selected input channels contain time-stamped measurements. Check the voltage units, sampling period and recorded file when saving is enabled.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
