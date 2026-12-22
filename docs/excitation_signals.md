---
title: Excitation signals
description: Configure open-loop excitation for identification and data-driven control.
---

# Excitation signals

In **System Identification** or **Data-Driven Control**, choose an **Excitation** and select **Configure signal**. The editor shows the parameters for that signal and keeps its settings when you switch between signals during the session. In DDC, you can review or change the selection again in the cycle window before starting collection.

| Signal | Parameters | When to use it |
| --- | --- | --- |
| PRBS | Low and high levels, register length, seed, samples per bit | Repeatable broadband excitation with two levels. Use [Automatic PRBS design](automatic_prbs.md) to choose the timing from a step response. |
| APRBS | Level range, baseline, minimum and maximum hold times, seed | Explore amplitude-dependent dynamics with different levels and dwell times. |
| Multisine | Period, tone frequencies, amplitudes, phases or phase seed, operating level | Concentrate excitation at specific frequencies. Choose tones that fit an integer number of cycles into the sample-aligned period. |
| Chirp | Start and end frequencies, linear or logarithmic sweep, sweep duration, amplitude, operating level | Explore a frequency range in a known order. |
| Band-limited noise | Lower and upper cutoff frequencies, AC RMS, operating level, seed | Excite a frequency band reproducibly. Check the peaks in the preview against the output limits. |
| Ternary PRS | Three ordered voltage levels, hold time, seed | Excite the plant with three repeatable output levels. |
| Double pulse | Baseline, both pulse levels and durations, lead, gap, recovery | Probe transient responses and recovery at two pulse levels. |

The preview shows the time trace, voltage range, AC RMS and crest factor. Multisine and band-limited noise also show the amplitude spectrum. Frequency limits are evaluated against the Nyquist frequency. Hold times and block lengths use the sample grid, while periodic signals and double pulses are collected as complete blocks. The configured duration is the time budget. For Arduino, the preview accounts for the PWM resolution, and the three ternary levels must map to three different PWM values.

System Identification uses separate fitting and validation data. For multisine, chirp and double pulse it needs at least two complete blocks after warmup, or three when reserving a separate test interval. For APRBS, band-limited noise and ternary PRS, the applied input must vary in both portions. DDC checks the new signals' recorded sample count, timing, signal variation and NCbT regression before closing the loop. If a check fails, the cycle reports the reason and retains the data already collected.

Compare a PRBS and a chirp at the same sample period and voltage limits in the [excitation design notebook](jupyter_notebooks.md#offline-system-identification-examples).

## Recordings

With saving enabled, the six additional signals produce `excitation.dat` with time in seconds, requested voltage, applied voltage and measured response, plus `excitation.json` with the signal, parameters, effective timing and sample counts. In DDC, select `excitation.dat` for **u** and leave **y** blank to load the open-loop recording. Keep the JSON beside the data. It identifies the command alignment (`command_offset_samples`) and the recorded sample count. Incomplete recordings cannot be used for control. When identification files already exist, PYDAQ saves the new recording in a separate `pydaq-` subfolder. Original PRBS recordings, including `prbs.dat` and earlier separate vector files, remain supported.

## Simulation comparison

The regression tests exercise the seven signals on the Arduino and NI-DAQ paths with a 40 ms sample period, up to 8 s of open-loop recording and requested voltages between 0.5 V and 4.5 V. Within each workflow, the plant and model settings are fixed across signals. System Identification uses simulated devices, including Arduino PWM and ADC resolution. DDC uses its simulation mode and records a 2 s closed-loop response at a constant setpoint of 2.5 V.

| Signal | Identification RRSE, Arduino | Identification RRSE, NI-DAQ | DDC tracking RMSE, Arduino (V) | DDC tracking RMSE, NI-DAQ (V) |
| --- | ---: | ---: | ---: | ---: |
| PRBS | 0.001325 | < 0.000001 | 0.711 | 0.554 |
| APRBS | 0.002906 | < 0.000001 | 0.711 | 0.481 |
| Multisine | 0.003256 | < 0.000001 | 0.706 | 0.481 |
| Chirp | 0.002565 | < 0.000001 | 0.711 | 0.478 |
| Band-limited noise | 0.009055 | < 0.000001 | 0.711 | 0.484 |
| Ternary PRS | 0.002210 | < 0.000001 | 0.709 | 0.477 |
| Double pulse | 0.001944 | < 0.000001 | 0.711 | 0.477 |

RRSE is the root relative squared error on held-out identification data. Tracking RMSE is the root mean square difference between the setpoint and measured output, including the startup transient. The measured sample counts vary because some signals use only whole blocks. Physical validation of the six additional signals requires connected devices.
