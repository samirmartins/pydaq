---
title: Automatic PRBS design
description: Design a PRBS from a step response for system identification or data-driven control.
---

# Automatic PRBS design

Try the [excitation design notebook](jupyter_notebooks.md#offline-system-identification-examples) to calculate the bit duration and register length for an RC circuit before connecting a board.

## System Identification

1. Select the device and channels, then set the sample period and session duration. Open **Configure signal** with PRBS selected.
2. Check **Auto-design PRBS** and set the low and high output levels. The Arduino preview shows the voltages after rounding down to available PWM duty cycles. Use levels appropriate for the plant and the operating point.
3. Choose **Apply**, then start the experiment. PYDAQ holds the lower level until the initial output stabilizes, applies the step and checks that the output has responded and stays within its settling band. The step has a separate time budget equal to the session duration. Close the progress window to cancel.
4. When the step passes the checks, PYDAQ estimates a local time constant and settling time, releases the step output and collects the calculated PRBS on the same channels. The session summary shows the estimate, register length, samples per bit and PRBS duration. If the measurement or design fails, the session displays the cause and ends before PRBS collection.

Clear the checkbox to recover the manual register length and samples per bit. The manual preview shows the sequence at the selected sample period.

The design fits a first-order response with dead time and checks for settling within a 5% band around the measured change. The duration of each PRBS bit is an integer multiple of the sample period and between one tenth and one third of the estimated time constant. A complete period must cover the settling time. A short time budget, an undersampled or inconclusive response, clipping or a timing error can prevent a design. [Explanation of the timing rule](https://repositorio.ufpa.br/server/api/core/bitstreams/9a828f35-a521-4974-be9d-081eab26c44b/content#page=45)

A fixed-duration run collects two complete periods after its warmup and alignment reserves. Select **Automatic model selection** or **Multiobjective identification** before starting to reserve three periods for training, validation and testing. **Live identification** repeats the initial design until stopped. A later offline search needs three complete periods. Data already inspected live cannot serve as an independent test.

When saving is enabled, the [preliminary step files](experiment_output_files.md#automatic-prbs-design) store the trace. In `timing.json`, `prbs_step` contains the diagnosis and `prbs_design` contains the design, applied clock and recorded sample count. For Live runs, `expected_samples` is null. `prefix_samples`, `complete_periods` and `trailing_samples` separate the initial reserve, usable periods and unfinished tail. When a model is kept, `model_interval` gives its start and exclusive end in samples.

## Data-Driven Control (NCbT)

Open the cycle window and select **Auto-design PRBS** on **PRBS collection**. Set the sample period, available collection time and excitation levels. Enter the fastest time constant of interest and the settling time or load a single-channel Step Response folder with `time.dat`, `input.dat` and `output.dat`. Keep `timing.json` with the recording to use the recorded step time. For older folders without this file, PYDAQ estimates the transition from the sampled input. The Workbench also offers **Open Step Response** and **Use last Step Response** for matching device and channel settings.

Review the estimated curve and the design when using a recording. Choose **Apply design** to use the calculated settings. **Use manual PRBS** restores editing of the manual settings. For instrument length ℓ and p controller basis functions, NCbT requires p ≤ 2ℓ + 1. Automatic design reserves at least max(20, 2ℓ + p) samples per period. Even a long enough recording can fail if the excitation does not distinguish the controller terms. PYDAQ checks the rank and conditioning before closing the loop. With saving enabled, the PRBS design accompanies the NCbT recordings.
