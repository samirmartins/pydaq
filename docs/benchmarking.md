---
title: Performance Benchmark
description: Find the shortest sample period that your board and computer sustain, for
  acquisition and for closed-loop control.
---

# Performance Benchmark – Minimum Supported Sampling Period Evaluation { #benchmarking-minimum-supported-sampling-period-evaluation }
The benchmark answers two questions for the selected board and the number of inputs your experiment uses:

* **Acquisition** checks the selected inputs. On Arduino the report separates ADC rate and interval statistics from host delivery. The measured board rate must be within 1% of the request with regular intervals and no detected losses. This check does not exercise scheduled output changes. Allow additional time for [Step Response and PRBS](arduino_firmware.md#sampling-limits). NI-DAQ starts at the fastest rate the driver reports.
* **Control** (PID, LQR and Data-Driven Control). The computer reads the inputs, computes the control law and writes the output in every cycle. The baseline probe measures that round trip and recommends 1.5 times the time that 99% of the cycles stay under, rounded up to 1, 2 or 5 × 10ⁿ. It then runs at that period, doing in every cycle the same work as an LQR cycle. It keeps the period if at most 1% of the cycles end late, and otherwise tries the next value, for up to 10 seconds.

Open it from **Performance Benchmark** under **Tools** in the left rail. Choose the device and the number of inputs, then press **Start**. Duration depends on the number of rates tested. Use **Cancel** to stop.

The window shows each answer as **Ts ≥** a period, with what limits it, and a histogram of the control round trip with the recommended Ts marked. **Show details** opens the report with every period tried, and **Copy report** puts it on the clipboard.

For scheduled feedback on PYDAQ3 and NI-DAQ, PYDAQ repeats the candidate period twice with the active I/O path, including output confirmation where available. A failed clock check advances to a longer period. The round-trip histogram describes the initial host probe. Clock checks use the 99th percentile of the absolute scan interval error. The simulated NI label means the result only describes driver behavior on this computer. Test actual hardware before selecting a physical operating limit.

The control check runs without the real-time plot, which adds load while an experiment runs. If you choose a Ts close to the recommended one, leave some margin.

## Reading the PYDAQ4 results

The **Acquisition** card recommends a continuous input period with **Maximum precision** selected. **Show details** compares that profile (125 kHz ADC clock) with **Maximum performance** (1 MHz ADC clock). Select performance explicitly in Data Acquisition. A faster conversion can reduce effective resolution. The clock frequency differs from the rate of completed scans. The report gives the rate per channel and the total conversion rate.

The comparison uses 128 scans at a common nominal aggregate rate of 2,000 conversions/s for each of four ADC clocks. The report shows the rate corrected for the measured board clock relative to the host. Use a stable input away from the rails. The range, mean, standard deviation and fraction of codes at 0 or 1023 describe the observed input. Changes in the source also contribute to the spread. Measuring absolute accuracy or effective bits requires an independent reference.

PYDAQ searches integer timer periods, including rates above 50 kS/s when feasible. Each peak and its recommendation must pass three consecutive trials each. The recommended period adds at least 10% to the peak period. A result at the shortest candidate period gives the highest tested rate. These are short confirmations. Retest the intended recording duration with the actual filters, plot and outputs.

The **Control** card uses a separate search with confirmed actions, a combined PID, LQR and three-filter Data-Driven workload, and zero missed deadlines. The card shows the fastest confirmed rate and the recommended rate separately. If a short probe fails confirmation, PYDAQ increases the period until three trials pass, then bisects the interval between failure and success to within 1% or one timer step. Timing variation can change the result between runs.

For each successful trial PYDAQ measures the largest delay above the median for ADC-to-action and for host receipt through acknowledgement. It adds the larger of these two excursions to the 99th percentile of absolute scan interval error. The largest such sum across successful trials sets the initial margin, rounded up to a 4 µs step. The recommendation must pass three independent trials. On failure, only the margin doubles. If the margin cannot be confirmed, the peak remains visible without a recommendation. Validate the intended controller and duration before relying on a short result.

The physical command stays at zero. The details separate board time from ADC read to action, Python processing and command acknowledgement. The histogram comes from the initial host probe.

PYDAQ stores recommendations under the user cache directory in `pydaq/benchmarks` when a unique serial number is available. Reuse requires matching board, firmware, computer, port, channels, workload and link. A generic bridge without a unique ID requires a new measurement. Use the acquisition result for continuous input only. Scheduled changes and generation have their own timing constraints.

!!! warning
    The control test holds `D9` (Arduino) or the first analog output of the selected device (NI-DAQ) at 0 V. NI-DAQ devices without analog outputs are tested with readings only.

<figure class="demo-media"><video controls preload="none" poster="/img/benchmarking.png" aria-label="Performance Benchmark — illustrative walkthrough"><source src="/img/benchmarking_gif.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Performance Benchmark — illustrative walkthrough. <a href="/img/benchmarking_gif.mp4">Download video</a></figcaption></figure>

