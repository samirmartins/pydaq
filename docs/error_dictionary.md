---
title: Error dictionary and troubleshooting
description: Find the meaning of PYDAQ configuration, hardware, matrix and file errors,
  with practical troubleshooting steps.
---

# Error Dictionary

Quick reference for common PYDAQ errors and how to fix them. Terminal messages start with `[PYDAQ]`; `{…}` marks values filled in at run time.

---

## General Configuration Errors

| Error Reference | GUI Message | Terminal Message | Module | How to Fix |
|----------------|------------|-----------------|--------|------------|
| Empty Save Path | Missing configuration: Please ensure device, channels, and save path are properly defined. | [PYDAQ] Missing configuration: Empty save path. | Data Acquisition, Open-Loop Experiment, System Identification, PID, LQR, Data-Driven Control (Arduino) | Choose a folder to save the data. |
| Empty Data Path | Missing configuration: Please ensure device, channels, and save path are properly defined. | [PYDAQ] Missing configuration: Empty data path. | Signal Generation | Choose the signal file. |
| Invalid COM Port | Missing configuration: Please ensure device, channels, and save path are properly defined. | [PYDAQ] Missing configuration: No valid COM port selected. | Arduino: Data Acquisition, Signal Generation, Open-Loop Experiment, System Identification, PID, LQR | Select the board's port (**Refresh** if it is missing) and check the USB cable. |
| Sample Period Too Short | — | [PYDAQ] ts = {ts} s is too short for {n} Arduino channel(s): use ts >= {minimum} s (at most {rate} Hz). | Arduino | Use at least the period shown, or fewer inputs. See [Sampling Limits](arduino_firmware.md#sampling-limits). |
| Input Not Accepted by the Terminal Configuration | — | {inputs} do not accept the {terminal} terminal configuration. Select other analog inputs or another terminal configuration. | NI-DAQ | The input list only offers compatible inputs; this appears when code or a saved setting asks for another one. Choose another input or configuration. |

---

## Dimension Errors

| Error Reference | GUI Message | Terminal Message | Module | How to Fix |
|----------------|------------|-----------------|--------|------------|
| Channel Not Defined | Dimension mismatch: Number of selected channels incorrect. | [PYDAQ] Dimension mismatch: Please ensure device and channel are properly defined. | System Identification, Signal Generation (NI-DAQ), Open-Loop Experiment (NI-DAQ), PID (Arduino) | Select one input and one output channel. |
| Invalid Channel Format | Dimension mismatch: Number of selected channels incorrect. | [PYDAQ] Dimension mismatch: Invalid channel format selected. | PID Control (NI-DAQ) | Select both the analog input and the analog output. |
| Channel Dimension Mismatch | Dimension mismatch: The number of selected channels does not match the data structure. | [PYDAQ] Dimension mismatch: The number of selected channels does not match the data structure. | Signal Generation | Select one output per column of the signal file. |
| PID Tuning Mismatch | Dimension mismatch: Number of selected channels incorrect. | [PYDAQ] Dimension mismatch: PID tuning requires exactly 1 AI channel and 1 AO channel (SISO). | Open-Loop Experiment | Select exactly one input and one output when **Estimate PID parameters** is on. |
| LQR Matrix Dimension Mismatch | Dimension mismatch: Number of selected channels incorrect. | [PYDAQ] Dimension mismatch: Matrix A must be {n_states}x{n_states} … / Matrix B must be {n_states}x{n_inputs} … | LQR Control | A has one row and column per input channel (state); B has one column per output channel. |
| LQR Reference Dimension Mismatch | Dimension mismatch: Number of selected channels incorrect. | [PYDAQ] Dimension mismatch: Reference X_ref must have {n_states} columns … / Reference U_eq must have {n_inputs} columns … | LQR Control | Give X_ref one column per state and U_eq one column per output. |

---

## System Identification Errors

| Message | What to check |
| --- | --- |
| SysIdentPy {version} is loaded | For MERR and Pareto analysis, install `sysidentpy==0.9.2` in the environment running PYDAQ and restart the application or notebook kernel. |
| No model passed validation | Review the rejection reasons. Check the input–output response, model lags and static input range. Try the [Pareto notebook](jupyter_notebooks.md#offline-system-identification-examples) with a known plant. |
| No candidate produced a usable validation prediction | Check that the scored interval contains varying input and output samples. Reduce the lag limits or acquire a longer recording. |

For standalone MERR, match the static file length to the dynamic training segment. [Pareto analysis](identification_models.md#multiobjective-identification) handles different lengths automatically.

## LQR Errors

| Error Reference | GUI Message | Terminal Message | Module | How to Fix |
|----------------|------------|-----------------|--------|------------|
| Matrices Not Defined | Missing configuration: LQR Matrices (A, B, Q, R) must be defined before running. | [PYDAQ] Missing configuration: Matrices are not defined. Cannot simulate or run control. | LQR Control | Define A, B, Q and R before running. |
| Reference Error | Missing configuration: Please ensure device, channels, and save path are properly defined. | [PYDAQ] Missing configuration: Reference Tracking is enabled but X_ref or U_eq are empty. | LQR Control | Fill in the reference or disable tracking. |

---

## Hardware Errors

| Error Reference | GUI Message | Terminal Message | Module | How to Fix |
|----------------|------------|-----------------|--------|------------|
| Firmware Not Detected | Firmware not detected or outdated. Open Tools > Hardware Setup to upload the firmware. | [PYDAQ] PyDAQ Firmware not detected on this board! Open Tools > Hardware Setup to upload the firmware. | Arduino: Data Acquisition, Open-Loop Experiment, System Identification, PID, LQR | Upload the current firmware in **Tools → Hardware Setup** and press **Check firmware**. |
| Firmware Not Detected | Firmware not detected on this board. Open Tools > Hardware Setup to upload the firmware. | [PYDAQ] PyDAQ Firmware not detected on this board! Open Tools > Hardware Setup to upload the firmware. | Arduino: Signal Generation, PID window | Same as above. The Data-Driven Control window shows the terminal message. |
| No Reply from the Board | — | No valid reply from the board. Check the USB cable and connection, then try again. | Arduino | The firmware is present but the board did not answer. Reconnect the cable and try again. |
| Old Firmware | — | PYDAQ3 required for measured time. Upload firmware in Tools > Hardware Setup. | Arduino | The board has an old firmware. Upload the current one. |
| Input or Pin Not on the Board | — | [PYDAQ] {board} has A0 to A{n}; A{k} is not available. / [PYDAQ] {board} has D2 to D{n}; D{k} is not available. | Arduino | Choose an input or pin that the board has. See the [pin table](arduino_firmware.md#key-features). |
| Inputs Above A5 or Pins Above D13 | — | [PYDAQ] Upload the current firmware in Tools > Hardware Setup to use inputs above A5 or pins above D13. | Arduino | Upload the current firmware. |
| Serial Port Not Opened | — | [PYDAQ] Hardware error: Failed to open serial port {port}. Details: {error} | Arduino: Data Acquisition, Signal Generation, Open-Loop Experiment, System Identification, LQR | Close other programs using the port (Arduino IDE, serial monitor), reconnect the board and check port permissions. |
| No Data from the Board | — | [PYDAQ] Timeout waiting for binary data frames from Arduino. | Data Acquisition, Open-Loop Experiment, System Identification (Arduino) | Check the cable and the firmware, then repeat. |
| Lost Samples | — | [PYDAQ] {n} Arduino frame(s) dropped during acquisition. Consider increasing ts. | Data Acquisition, Open-Loop Experiment, System Identification (Arduino) | Inspect the gaps in `time.dat` and the counters in `timing.json`. Increase Ts and repeat. |
| Late Output | — | [PYDAQ] The Arduino received an output change too late, so the saved input may be shifted in time. Consider increasing ts. | Open-Loop Experiment, System Identification (Arduino) | Increase the sample period and repeat. |
| Output Queue Overflow | — | [PYDAQ] Arduino output queue overflow. Input history is incomplete. | Open-Loop Experiment, System Identification (Arduino) | Increase the sample period and repeat. |
| Computer Behind the Board | — | [PYDAQ] Host is behind the Arduino stream. Check losses in timing.json. / [PYDAQ] Host is behind the NI sample clock. Check the driver sample counts. | Arduino and NI-DAQ | The computer could not keep up. Close other programs, turn off the real-time plot or increase Ts. |
| Missed Deadline | — | [PYDAQ] Host missed a sampling deadline … / an output deadline … / an LQR deadline … | Data Acquisition, Signal Generation, Open-Loop Experiment, System Identification, LQR | One cycle ran late; the recorded times show it. If it repeats, increase Ts. |
| Control Deadline Missed | — | [PYDAQ] Control deadline missed. The cycle was skipped. | PID Control (Arduino) | The computer paused for longer than one cycle. The session goes on; the output can drop briefly and `timing.json` marks the recording as not valid. |
| Invalid Frame | — | [PYDAQ] Invalid frame from Arduino: {frame}. Keeping the last valid reading. | PID Control, Data-Driven Control | One reading was lost. If it repeats, check the cable or increase the sample period. |
| Output May Still Be On | — | [PYDAQ] Hardware error: could not set {channels} to 0 V, so the output may still be on. | Signal Generation, Open-Loop Experiment, System Identification (NI-DAQ) | Disconnect the load and check the device before the next experiment. |
| Unsynchronized Start | — | [PYDAQ] The input and the output are not synchronized. Details: {error} | Open-Loop Experiment, System Identification (NI-DAQ) | The device does not share the start trigger, so the recorded input may be shifted in time. |
| NI-DAQmx Driver Missing | NI-DAQmx drivers not found! Please install NI-MAX. / NI-DAQmx drivers not found! Cannot start hardware acquisition. | [PYDAQ] NI-DAQmx drivers not found! Cannot start hardware acquisition. / … Cannot start hardware control. | NI-DAQ | Install the NI-DAQmx driver (NI MAX). |
| Session Cancelled or Failed | Session cancelled / Session failed | — | Data-Driven Control (NI-DAQ) | **Cancelled**: the cycle was stopped; the summary shows the samples collected in each phase. **Failed**: read the error below the heading. |

---

## File Errors

| Error Reference | GUI Message | Terminal Message | Module | How to Fix |
|----------------|------------|-----------------|--------|------------|
| Trajectory File Mismatch | Trajectory File Mismatch: Session duration must match the uploaded trajectory file. | [PYDAQ] Trajectory File Mismatch: Session duration must be exactly {expected}s to match the uploaded trajectory file. | LQR Control | Set the session duration to (number of rows × sample period) of the file. |
| Invalid File Format | Missing configuration: Unsupported file format. | [PYDAQ] Missing configuration: Unsupported file format. | Signal Generation | Use a text file (`.dat`) with one column per output, values separated by spaces. Files with commas (CSV) are not read. |

---

## Code-Level Errors and Support

If you are using PYDAQ via the Command Line Interface (CLI) or as an API in your own Python scripts, you bypass the Graphical User Interface (GUI) safety locks. In these cases, invalid parameters will not trigger a friendly GUI pop-up. Instead, you will encounter standard Python tracebacks (e.g., `ValueError`, `TypeError`, or `IndexError`) directly in your terminal.

If an error occurs without a clear `[PYDAQ]` warning tag, or if you encounter unexpected behavior during pure code execution, it is highly likely a code-level implementation issue or an edge case not covered by our current checks.

Do not hesitate to reach out! We encourage users and developers to report these issues, open pull requests, or contact the core development team through our GitHub repository. Your feedback is essential to making PYDAQ more robust.

## Related setup guides

- [Arduino](getting_started/arduino.md)
- [NI-DAQ](getting_started/nidaq.md)
- [Report an issue](https://github.com/samirmartins/pydaq/issues) with a minimal reproducible example and no private data.
