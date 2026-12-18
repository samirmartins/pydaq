---
title: Digital filtering with Arduino
description: Configure FIR and IIR digital filters for Arduino signal acquisition
  and inspect the filtering result in real time.
---

# Digital Filtering with Arduino

**Before you start:** [Configure Arduino](getting_started/arduino.md). Physical acquisition or output requires a connected device.

## Filtering using Graphical User Interface (GUI)

To configure digital filters, run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

In **Data Acquisition**, set **Digital filter** to **Configure…** to open the filter window. Closing it without applying the settings leaves the filter **Off**.

![Digital filter window — interface preview](img/digital_filter_window_arduino.png)

## Parameters

- **Filter**: Select the type of filter to use — FIR or IIR.

- **Plot frequency response**: Choose whether to display the filter's frequency response after data acquisition. One window shows the spectrum of every channel before and after filtering and the theoretical response |H(f)| of the designed filter. **dB** switches all three plots between linear and decibel scales. FIR spectra are in percent of each channel's peak.

- **Filter design**: Select the design method for the filter.

- **Order**: Specify the filter order by entering a numerical value.

- **Type**: Define the filter type — choose from Lowpass, Highpass, Bandpass, or Bandstop.

- **Cutoff**: Set the filter’s cutoff frequency (or frequencies, depending on the filter type).

## Real-Time Filter

After configuring the digital filter parameters, they will be applied to the real-time data acquisition, as shown in the recording below:

<figure class="demo-media"><video controls preload="none" poster="/img/digital_filter_window_arduino.png" aria-label="Digital filtering with Arduino — recorded walkthrough"><source src="/img/filters_gif.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Digital filtering with Arduino — recorded walkthrough. <a href="/img/filters_gif.mp4">Download video</a></figcaption></figure>



## Expected results

The filtered signal should show the intended attenuation relative to the unfiltered measurements. Confirm filter order, cutoff and sample rate before interpreting the result.

**On the PYDAQ test bench** (Arduino Mega, `D9` → 2 kΩ → `A0` with 22 µF to ground, τ ≈ 46 ms): the FIR and IIR outputs differed from SciPy, started from zero, by at most 0.73 µV.

Filtered and raw values share the ADC timestamps. The filter retains its own phase delay. If the scan is irregular, PYDAQ keeps the raw series and disables uniform filtering for that recording.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
