---
title: Error dictionary and troubleshooting
description: Find the meaning of PYDAQ configuration, hardware, matrix and file errors,
  with practical troubleshooting steps.
---

# ERROR DICTIONARY

Quick reference for common PYDAQ errors and how to fix them.

---

## General Configuration Errors

| Error Reference | GUI Message | Terminal Message | Module | How to Fix |
|----------------|------------|-----------------|--------|------------|
| Empty Save Path | Missing configuration: Please ensure device, channels, and save path are properly defined. | [PYDAQ] Missing configuration: Empty save path. | All (except Signal Generation) | Define a valid save path before running. |
| Empty Data Path | Missing configuration: Please ensure device, channels, and save path are properly defined. | [PYDAQ] Missing configuration: Empty data path. | Signal Generation | Provide a valid data file path. |
| Invalid COM Port | Missing configuration: Please ensure device, channels, and save path are properly defined. | [PYDAQ] Missing configuration: No valid COM port selected. | ALL Arduino | Select the correct COM port and ensure the device is connected. |

---

## Dimension Errors

| Error Reference | GUI Message | Terminal Message | Module | How to Fix |
|----------------|------------|-----------------|--------|------------|
| Channel Not Defined | Dimension mismatch: Number of selected channels incorrect. | [PYDAQ] Dimension mismatch: Please ensure device and channel are properly defined. | System Identification | Select at least one input and output channel. |
| Invalid Channel Format | Dimension mismatch: Number of selected channels incorrect. | [PYDAQ] Dimension mismatch: Invalid channel format selected. | PID Control | Ensure the channel format follows the device standard. |
| Channel Dimension Mismatch | Dimension mismatch: Number of selected channels incorrect. | [PYDAQ] Dimension mismatch: The number of selected channels does not match the data structure. | Signal Generation | Ensure selected AI and AO channels match data dimensions. |
| PID Tuning Mismatch | Dimension mismatch: Number of selected channels incorrect. | [PYDAQ] Dimension mismatch: PID tuning requires exactly 1 AI channel and 1 AO channel (SISO). | Step Response | Select exactly one AI and one AO channel when "Calculate PID" is enabled. |
| LQR Matrix Dimension Mismatch | Dimension mismatch: Number of selected channels or matrix dimensions are incorrect. | [PYDAQ] Dimension mismatch: Matrix A must be {n_states}x{n_states} / Matrix B must be {n_states}x{n_inputs}. | LQR Control | Verify A and B matrices dimensions follow state-space rules for the selected AI/AO channels. |
| LQR Reference Dimension Mismatch | Dimension mismatch: Number of selected channels or matrix dimensions are incorrect. | [PYDAQ] Dimension mismatch: Reference X_ref must have {n_states} columns / U_eq must have {n_inputs} columns. | LQR Control | Ensure reference state and input vectors match the dimensions of matrices A and B. |

---

## LQR Errors

| Error Reference | GUI Message | Terminal Message | Module | How to Fix |
|----------------|------------|-----------------|--------|------------|
| Matrices Not Defined | Missing configuration: LQR Matrices (A, B, Q, R) must be defined before running. | [PYDAQ] Missing configuration: Matrices are not defined. Cannot simulate or run control. | LQR Control | Define A, B, Q, R matrices before running. |
| Reference Error | Missing configuration: Please ensure device, channels, and save path are properly defined. | [PYDAQ] Missing configuration: Reference Tracking is enabled but X_ref or U_eq are empty. | LQR Control | Provide valid reference vectors or disable tracking. |

---

## Hardware Errors

| Error Reference | GUI Message | Terminal Message | Module | How to Fix |
|----------------|------------|-----------------|--------|------------|
| Firmware Not Detected | Firmware not detected on this board. Open Tools > Hardware Setup to upload the firmware. | [PYDAQ] PyDAQ Firmware not detected on this board! Open Tools > Hardware Setup... | ALL Arduino | Upload the firmware via **Tools → Hardware Setup** with Arduino selected. |
| Timing protocol | PYDAQ3 required | PYDAQ3 required for measured time | Arduino acquisition and control | Upload the matching [firmware](arduino_firmware.md) and check the board again. |
| Lost Samples | — | [PYDAQ] {n} Arduino frame(s) dropped during acquisition. Consider increasing ts. | Data Acquisition, Step Response, System Identification | Inspect the gaps in `time.dat` and the counters in `timing.json`. Increase Ts and repeat. A gap alone cannot identify the cause. |
| Late Output | — | [PYDAQ] The Arduino received an output change too late, so the saved input may be shifted in time. Consider increasing ts. | Step Response, System Identification (Arduino) | Increase the sample period and repeat the experiment. |
| Invalid Frame | — | [PYDAQ] Invalid frame from Arduino: {frame}. Keeping the last valid reading. | PID Control, Data-Driven Control | One reading was lost. If it repeats, check the cable or increase the sample period. |
| Output May Still Be On | — | [PYDAQ] Hardware error: could not set {channels} to 0 V, so the output may still be on. | Signal Generation, Step Response, System Identification (NI-DAQ) | Disconnect the load and check the device before the next experiment. |
| Unsynchronized Start | — | [PYDAQ] The input and the output are not synchronized. | Step Response, System Identification (NI-DAQ) | The device does not share the start trigger, so the recorded input may be shifted in time. |
| NI-DAQmx Driver Missing | NI-DAQmx drivers not found. | [PYDAQ] NI-DAQmx drivers not found. Cannot start hardware acquisition. | ALL NI-DAQ | Install NI-DAQmx drivers (NI-MAX). |

---

## File Errors

| Error Reference | GUI Message | Terminal Message | Module | How to Fix |
|----------------|------------|-----------------|--------|------------|
| Trajectory File Mismatch | Trajectory File Mismatch: Session duration must match the uploaded trajectory file. | [PYDAQ] Trajectory File Mismatch: Session duration must be exactly {expected}s to match the uploaded trajectory file. | LQR Control | Ensure the GUI session duration matches the (number of rows * sample period) of the uploaded file. |
| Invalid File Format | Missing configuration: Unsupported file format. | [PYDAQ] Missing configuration: Unsupported file format. | Signal Generation | Use a supported format (e.g., CSV). |

---

## Code-Level Errors and Support

If you are using PYDAQ via the Command Line Interface (CLI) or as an API in your own Python scripts, you bypass the Graphical User Interface (GUI) safety locks. In these cases, invalid parameters will not trigger a friendly GUI pop-up. Instead, you will encounter standard Python tracebacks (e.g., `ValueError`, `TypeError`, or `IndexError`) directly in your terminal.

If an error occurs without a clear `[PYDAQ]` warning tag, or if you encounter unexpected behavior during pure code execution, it is highly likely a code-level implementation issue or an edge case not covered by our current checks.

Do not hesitate to reach out! We encourage users and developers to report these issues, open pull requests, or contact the core development team through our GitHub repository. Your feedback is essential to making PYDAQ more robust.

## Related setup guides

- [Arduino](getting_started/arduino.md)
- [NI-DAQ](getting_started/nidaq.md)
- [Report an issue](https://github.com/samirmartins/pydaq/issues) with a minimal reproducible example and no private data.
