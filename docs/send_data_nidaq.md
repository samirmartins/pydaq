---
title: Signal generation with NI-DAQ
description: Configure NI-DAQ output channels and sample period to send user-defined
  signals from PYDAQ.
---

# Sending Data with NI-DAQ Boards

**Before you start:** [Configure NI-DAQ](getting_started/nidaq.md). Physical acquisition or output requires a connected device.

**NOTE**: before working with PYDAQ, device driver should be installed and working correctly as a DAQ (Data Acquisition)
device

## Sending Data using Graphical User Interface (GUI)

Using GUI to send data is really straightforward and require only
two lines of code:

```python
from pydaq.pydaq_global import PydaqGui

# Launch the interface
PydaqGui()
```

After this command, the graphical user interface screen will show up, where the
user should select the NI-DAQ option and go to the Send Data tab,
to be able to define parameters and start to send data.

![Send data nidaq gui](img/send_data_nidaq_gui.png)

The user is now able to select desired device, analog output channel and sample period. Also,
the user will determine whether the data will or not be plotted. The data that will be sent should be in
the output range defined, formatted as one data per line and saved as a .dat file. After
configuration is done, the user only needs to click on **SEND DATA** button to start the process.

## Sending data using command line

It will be presented how to use SendData (and send_data_nidaq) to send a signal using an NI-DAQ board.

First, import the library and define the parameters:

```python
# Importing PYDAQ
from pydaq.send_data import SendData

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
# Class SendData
s = SendData(data=data,
             device=device_name,
             channels=channel_used,
             ts=sample_period_in_seconds,
             ao_min=ao_min,
             ao_max=ao_max,
             plot_mode=will_plot)

# Method send_data_nidaq
s.send_data_nidaq()
```

If you choose to plot you can see the data sent on screen, as shown below:

![Sending data nidaq](img/sending_data_nidaq.png)

The following recording shows the experiment:

<figure class="demo-media"><video controls preload="none" poster="/img/sending_data_nidaq.png" aria-label="Signal generation with NI-DAQ — recorded demonstration"><source src="/img/senddata_nidaq.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Signal generation with NI-DAQ — recorded demonstration. <a href="/img/senddata_nidaq.gif">Legacy animated preview</a> · <a href="/img/senddata_nidaq.mp4">Download video</a></figcaption></figure>

## Expected results

The selected outputs follow the generated commands; confirm the actual signal with a measurement instrument and respect the device limits.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
