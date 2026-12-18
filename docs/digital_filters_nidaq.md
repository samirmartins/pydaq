---
title: Digital filtering with NI-DAQ
description: Design FIR and IIR filters in the PYDAQ graphical interface for real-time
  filtering of NI-DAQ measurements.
---

# Digital Filtering with NI-DAQ

**Before you start:** [Configure NI-DAQ](getting_started/nidaq.md). Physical acquisition or output requires a connected device.

**NOTE**: Before working with PYDAQ, the device driver should be installed and working correctly as a DAQ (Data Acquisition) device.

## Filtering using Graphical User Interface (GUI)

To configure digital filters, run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

In **Data Acquisition**, set **Digital filter** to **Configure…** to open the filter window. Closing it without applying the settings leaves the filter **Off**.

![Digital filter window — interface preview](img/digital_filter_window.png)

## Parameters

- **Filter**: Select the type of filter to use — FIR or IIR.

- **Plot frequency response**: Choose whether to display the filter's frequency response after data acquisition. One window shows the spectrum of every channel before and after filtering and the theoretical response |H(f)| of the designed filter. **dB** switches all three plots between linear and decibel scales. FIR spectra are in percent of each channel's peak.

- **Filter design**: Select the design method for the filter.

- **Order**: Specify the filter order by entering a numerical value.

- **Type**: Define the filter type — choose from Lowpass, Highpass, Bandpass, or Bandstop.

- **Cutoff**: Set the filter’s cutoff frequency (or frequencies, depending on the filter type).

## Real-Time Filter

After configuring the digital filter parameters, they will be applied to the real-time data acquisition, as shown in the recording below:

<figure class="demo-media"><video controls preload="none" poster="/img/digital_filter_window.png" aria-label="Digital filtering with NI-DAQ — illustrative walkthrough"><source src="/img/filters_nidaq.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Digital filtering with NI-DAQ — illustrative walkthrough. <a href="/img/filters_nidaq.mp4">Download video</a></figcaption></figure>



## Expected results

The filtered signal should show the intended attenuation relative to the unfiltered measurements. Confirm filter order, cutoff and sample rate before interpreting the result.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)

## Recording times

Filtered and raw data share timestamps. PYDAQ suppresses the filtered recording if the driver reports an acquisition error or a gap in scan positions. See [NI timestamps](get_data_nidaq.md#reading-ni-timestamps).
