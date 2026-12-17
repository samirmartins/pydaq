---
title: Performance Benchmark
description: Evaluate the minimum supported sample period and inspect timing jitter
  for your Arduino or NI-DAQ workflow.
---

# Performance Benchmark – Minimum Supported Sampling Period Evaluation { #benchmarking-minimum-supported-sampling-period-evaluation }
This benchmarking function was developed to test the computer's performance under high-frequency data acquisition conditions. Its primary purpose is to evaluate how the system behaves when subjected to extremely low sampling periods, simulating real-time processing demands.

The benchmark measures the two ways PYDAQ exchanges data with a board:

* **Open loop:** the board times the samples and sends them in blocks, as in Data Acquisition, Digital Filters, Step Response and System Identification. A rate is approved only if every sample arrives and the measured rate is at most 5% below the requested one.
* **Closed loop:** in every cycle the computer reads one input and writes one output, as in PID Control, LQR Control and Data-Driven Control. A period is approved if few cycles are late and the variation between cycles is at most 25% of the period.

Open it from **Performance Benchmark** under **Tools** in the left rail. It tests the device family selected at the top of the window.

At the end, the benchmark reports the highest safe rate for each case. Use the open-loop result to choose the sample period for acquisition and the closed-loop result for control.

!!! warning
    The closed-loop test writes 0 V to `D9` (Arduino) or to the first analog output of the selected device (NI-DAQ). NI-DAQ devices without analog outputs are tested with readings only.

<figure class="demo-media"><video controls preload="none" poster="/img/benchmarking.png" aria-label="Performance Benchmark — illustrative walkthrough"><source src="/img/benchmarking_gif.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Performance Benchmark — illustrative walkthrough. <a href="/img/benchmarking_gif.mp4">Download video</a></figcaption></figure>

