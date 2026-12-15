---
title: Digital filtering with NI-DAQ
description: Design FIR and IIR filters in the PYDAQ graphical interface for real-time
  filtering of NI-DAQ measurements.
---

# Digital Filtering with NI-DAQ

**Before you start:** [Configure NI-DAQ](getting_started/nidaq.md). Physical acquisition or output requires a connected device.

**NOTE**: Before working with PYDAQ, the device driver should be installed and working correctly as a DAQ (Data Acquisition) device.

## Filtering using Graphical User Interface (GUI)

Using the digital filters through the GUI is very simple, and with just two lines of code, you can open the GUI:

```python
from pydaq.pydaq_global import PydaqGui

PydaqGui()
```

After running the command, the GUI will appear. Navigate to the 'Get Data' screen, where you'll see a radio button to choose whether or not to apply the digital filters. When the 'Yes' option is selected, a new window will appear.

![Digital filter window](img/digital_filter_window.png)

## Parameters

- **Filter**: Select the type of filter to use — FIR or IIR.

- **Plot frequency response**: Choose whether to display the filter's frequency response after data acquisition.

- **Filter design**: Select the design method for the filter.

- **Order**: Specify the filter order by entering a numerical value.

- **Type**: Define the filter type — choose from Lowpass, Highpass, Bandpass, or Bandstop.

- **Cutoff**: Set the filter’s cutoff frequency (or frequencies, depending on the filter type).

## Real-Time Filter

After configuring the digital filter parameters, they will be applied to the real-time data acquisition, as shown in the image below:

<figure class="demo-media"><video controls preload="none" poster="/img/digital_filter_window.png" aria-label="Digital filtering with NI-DAQ — recorded demonstration"><source src="/img/filters_nidaq.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Digital filtering with NI-DAQ — recorded demonstration. <a href="/img/filters_nidaq.gif">Legacy animated preview</a> · <a href="/img/filters_nidaq.mp4">Download video</a></figcaption></figure>



## Expected results

The filtered signal should show the intended attenuation relative to the unfiltered measurements. Confirm filter order, cutoff and sample rate before interpreting the result.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
