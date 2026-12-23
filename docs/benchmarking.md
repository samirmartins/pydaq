---
title: Performance Benchmark
description: Find the shortest sample period that your board and computer sustain, for
  acquisition and for closed-loop control.
---

# Performance Benchmark { #benchmarking-minimum-supported-sampling-period-evaluation }

The benchmark finds the shortest sample period (Ts) that your board and computer sustain, for the number of inputs your experiment uses:

* **Acquisition**: reading the inputs at a fixed rate, with no lost samples and regular intervals.
* **Control** (PID, LQR and Data-Driven Control): reading the inputs, computing the control law and writing the output in every cycle, without missing deadlines.

!!! warning
    The benchmark holds `D9` (Arduino) or the first analog output of the selected device (NI-DAQ) at 0 V. Make sure the connected circuit accepts that. NI-DAQ devices without analog outputs are tested with readings only.

## Running it

Open **Performance Benchmark** under **Tools** in the left rail. Choose the device and the number of inputs, then press **Start**. The duration depends on how many periods it tries. **Cancel** stops it.

## Reading the result

![Performance Benchmark result with an Arduino Mega 2560](img/benchmarking.png)

Use the recommended sample period or longer. **Show details** includes the fastest verified rate and the margin used for the recommendation. **Unconfirmed** means the benchmark could not verify a recommendation.

With the latest Arduino firmware, **Acquisition** compares **Maximum precision** and **Maximum performance** for three workloads. Data Acquisition and Digital Filters share the input-only measurement. Step Response tests digital output timing with the selected number of inputs. System Identification tests binary excitation timing with A0 alone. D9 stays at 0 V throughout. PYDAQ warns if a matching digital experiment requests a shorter period than the saved recommendation. The warning does not block the run.

The histogram uses the final control check at the displayed Ts. The red line marks Ts. The orange line marks the 99th percentile (P99) of the plotted durations.

* **Arduino with periodic feedback** measures the time from the first ADC reading to the firmware output write.
* **Clocked NI-DAQ** measures the host interval from receiving the scan to completing the write. It does not measure the physical voltage transition.
* **Host-paced control** shows the duration of each read, compute and write cycle.

The histogram is hidden without an output or a confirmed period. **Show details** lists every period tried, and **Copy report** puts the report on the clipboard.

## Limits

* The trials are short. Before relying on a period close to the recommendation, run the real experiment with its duration, filters and outputs, and leave some margin.
* The control test runs without the real-time plot, which adds load during an experiment.
* Older Arduino firmware measures continuous input only. [PWM signals](arduino_firmware.md#sampling-limits), live fitting and plotting may require longer periods than the benchmark indicates.
* Results depend on the computer and may vary between runs.
* On Arduino, PYDAQ stores the recommendations and reuses them only for the same board, firmware, computer, port, channels and link. Boards without a unique serial number are measured again each time.
* With a simulated NI-DAQ device, the result only describes the driver on this computer.

## How the search works

**Acquisition.** On Arduino the measured board rate must stay within 1% of the request, with regular intervals and no losses. Each rate and its recommendation must pass three consecutive trials, and the recommendation adds at least 10% to the fastest period. NI-DAQ starts at the fastest rate the driver reports.

**Control.** PYDAQ first measures the round trip on the computer and starts from 1.5 times the time that 99% of the cycles stay under, rounded up to 1, 2 or 5 × 10ⁿ. It then confirms the period with the board. With PYDAQ4 firmware, each trial applies confirmed actions with the PID, LQR and Data-Driven workloads combined, and must not miss any deadline; after a failure PYDAQ lengthens the period, then bisects between failure and success to within 1%. The recommendation adds a margin measured from the trials and must pass three trials. With older firmware and on NI-DAQ, the candidate period is repeated twice through the real input and output path.
