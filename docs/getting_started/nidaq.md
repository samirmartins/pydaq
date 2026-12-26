---
title: NI-DAQ setup
description: Prepare your National Instruments data acquisition device, install NI-DAQmx, choose channels and run a first PYDAQ experiment.
---
# NI-DAQ setup

## Requirements

- A supported NI data acquisition device and the appropriate [NI-DAQmx driver](https://www.ni.com/en/support/downloads/drivers/download.ni-daq-mx.html).
- A supported operating system and a Python environment with PYDAQ installed.
- Correct wiring, voltage limits and terminal configuration for your particular device.

## Prepare the device

1. Verify the device and channel names with NI measurement utilities.
2. Launch PYDAQ, choose **NI-DAQ** in the device family list at the top and select the detected device (for example, `Dev1` only if that is its actual name).
3. Choose input channels, terminal configuration, sample period and session duration. Differential and referenced single-ended terminal modes must match the wiring. PYDAQ lists only the inputs that accept the selected mode.
4. Enable plotting and optionally save data to a writable experiment directory.

## First experiment

Follow [Data Acquisition with NI-DAQ](../data_acquisition_nidaq.md). Use a known signal within the configured and rated input ranges. Confirm that measurements and timestamps are plausible before connecting an output or running a closed-loop experiment.

Next: [Signal Generation](../signal_generation_nidaq.md), [Open-Loop Experiment](../open_loop_experiment_nidaq.md), [System Identification](../system_identification_nidaq.md) or [Performance Benchmark](../performance_benchmark.md).
