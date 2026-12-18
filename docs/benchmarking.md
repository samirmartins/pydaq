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
    The control test holds `D9` (Arduino) or the first analog output of the selected device (NI-DAQ) at 0 V. Make sure the connected circuit accepts that. NI-DAQ devices without analog outputs are tested with readings only.

## Running it

Open **Performance Benchmark** under **Tools** in the left rail. Choose the device and the number of inputs, then press **Start**. The duration depends on how many periods it tries. **Cancel** stops it.

## Reading the result

![Performance Benchmark result with an Arduino Mega 2560](img/benchmarking.png)

Each card shows **Ts ≥** the period to use and, below it, the rate. On Arduino with the current firmware this is the recommended period, which adds a safety margin to the fastest rate that passed (shown as *peak*). **Unconfirmed** means the margin could not be verified: only the peak is known.

The **Acquisition** card refers to the **Maximum precision** ADC profile. **Show details** compares it with **Maximum performance**, which converts faster with less resolution; select that profile in Data Acquisition if you need it.

The histogram shows how long the computer takes to read, compute and write one control cycle, with the recommended Ts marked. **Show details** lists every period tried, and **Copy report** puts the report on the clipboard.

## Limits

* The trials are short. Before relying on a period close to the recommendation, run the real experiment with its duration, filters and outputs, and leave some margin.
* The control test runs without the real-time plot, which adds load during an experiment.
* The acquisition result covers continuous input only. Step Response and System Identification change the output during the recording and need [longer periods](arduino_firmware.md#sampling-limits).
* Results depend on the computer and may vary between runs.
* On Arduino, PYDAQ stores the recommendations and reuses them only for the same board, firmware, computer, port, channels and link. Boards without a unique serial number are measured again each time.
* With a simulated NI-DAQ device, the result only describes the driver on this computer.

## How the search works

**Acquisition.** On Arduino the measured board rate must stay within 1% of the request, with regular intervals and no losses. Each rate and its recommendation must pass three consecutive trials, and the recommendation adds at least 10% to the fastest period. NI-DAQ starts at the fastest rate the driver reports.

**Control.** PYDAQ first measures the round trip on the computer and starts from 1.5 times the time that 99% of the cycles stay under, rounded up to 1, 2 or 5 × 10ⁿ. It then confirms the period with the board. With PYDAQ4 firmware, each trial applies confirmed actions with the PID, LQR and Data-Driven workloads combined, and must not miss any deadline; after a failure PYDAQ lengthens the period, then bisects between failure and success to within 1%. The recommendation adds a margin measured from the trials and must pass three trials. With older firmware and on NI-DAQ, the candidate period is repeated twice through the real input and output path.
