---
title: Performance Benchmark
description: Find the shortest sample period that your board and computer sustain, for
  acquisition and for closed-loop control.
---

# Performance Benchmark – Minimum Supported Sampling Period Evaluation { #benchmarking-minimum-supported-sampling-period-evaluation }
The benchmark answers two questions for the selected board and the number of inputs your experiment uses:

* **Acquisition** (Data Acquisition, Digital Filters, Step Response and System Identification). The board times the samples and streams them. The benchmark starts at the shortest period the link carries: for Arduino, what the serial link sends for the chosen inputs; for NI-DAQ, the fastest rate the driver reports. It keeps that period if every sample arrives at the requested rate, and otherwise tries longer ones.
* **Control** (PID, LQR and Data-Driven Control). The computer reads the inputs, computes the control law and writes the output in every cycle. The benchmark measures that round trip and recommends 1.5 times the time that 99% of the cycles stay under, rounded up to 1, 2 or 5 × 10ⁿ. It then runs at that period, doing in every cycle the same work as an LQR cycle. It keeps the period if at most 1% of the cycles end late, and otherwise tries the next value, for up to 10 seconds.

Open it from **Performance Benchmark** under **Tools** in the left rail. Choose the device and the number of inputs, then press **Start**. It takes about 10 seconds.

The window shows each answer as **Ts ≥** a period, with what limits it, and a histogram of the control round trip with the recommended Ts marked. **Show details** opens the report with every period tried, and **Copy report** puts it on the clipboard.

The control check runs without the real-time plot, which adds load while an experiment runs. If you choose a Ts close to the recommended one, leave some margin.

!!! warning
    The control test holds `D9` (Arduino) or the first analog output of the selected device (NI-DAQ) at 0 V. NI-DAQ devices without analog outputs are tested with readings only.

<figure class="demo-media"><video controls preload="none" poster="/img/benchmarking.png" aria-label="Performance Benchmark — illustrative walkthrough"><source src="/img/benchmarking_gif.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Performance Benchmark — illustrative walkthrough. <a href="/img/benchmarking_gif.mp4">Download video</a></figcaption></figure>

