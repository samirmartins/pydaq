---
title: Sampling and benchmarking
description: Evaluate the minimum supported sample period and inspect timing jitter
  for your Arduino or NI-DAQ workflow.
---

# Benchmarking – Minimum Supported Sampling Period Evaluation
This benchmarking function was developed to test the computer's performance under high-frequency data acquisition conditions. Its primary purpose is to evaluate how the system behaves when subjected to extremely low sampling periods, simulating real-time processing demands.

The function runs a controlled loop for a specified duration, attempting to execute iterations at fixed time intervals defined by the user. During execution, the actual time between each iteration is measured and logged. This allows for the analysis of processing consistency, timing deviations, and the system's ability to maintain the desired sampling rate.

At the end of the test, the function automatically estimates and reports the minimum sampling period that the system can reliably support without significant timing violations or data loss. This result helps developers understand the performance limits of the target machine and configure their applications accordingly.

<figure class="demo-media"><video controls preload="none" poster="/img/benchmarking.png" aria-label="Sampling and benchmarking — recorded demonstration"><source src="/img/benchmarking_gif.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Sampling and benchmarking — recorded demonstration. <a href="/img/benchmarking_gif.gif">Legacy animated preview</a> · <a href="/img/benchmarking_gif.mp4">Download video</a></figcaption></figure>

