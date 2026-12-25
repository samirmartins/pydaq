---
title: Core Python API
description: Find public PYDAQ classes, entry points and essential parameters for acquisition, generation, identification and control.
---
# Core Python API

This reference covers the Python API for PYDAQ 0.0.9. The desktop interface uses the same library. Hardware calls require a configured device.

| Class / import module | Main method | Essential settings |
| --- | --- | --- |
| `GetData` · `pydaq.get_data` | `get_data_arduino`, `get_data_nidaq` | `channels`, `ts` (seconds), `session_duration` (seconds), `save`, `plot_mode`; optional `filter_coefs` |
| `SendData` · `pydaq.send_data` | `send_data_arduino`, `send_data_nidaq` | `data`, `channels`, `ts`, output limits `ao_min` and `ao_max` |
| `OpenLoopExperiment` (`StepResponse`) · `pydaq.step_response` | `step_response_arduino`, `step_response_nidaq` | `ao_channels`, `ai_channels`, `step_time` (seconds), `step_min`, `step_max`, `input_signal`, `ts` |
| `GetModel` · `pydaq.get_model` | `get_model_arduino`, `get_model_nidaq` | `degree`, `out_lag`, `inp_lag`, `prbs_bits`, `var_tb`, `ts`, `automatic_prbs`, `selection_method`, `information_criterion`, `basis`, `estimator` |
| `PIDControl` · `pydaq.pid_control` | `update`, `simulate_system`, hardware control methods | `Kp`, `Ki`, `Kd`, `setpoint`, `period` (seconds) |
| `LQRControl` · `pydaq.lqr_control` | `simulate_lqr`, `lqr_control_arduino`, `lqr_control_nidaq` | `ts`, `session_duration`, discrete matrices set on the instance; use NumPy arrays for A, B, Q and R |
| `DataDrivenControl` · `pydaq.data_driven_control` | `tune_ncbt_open_loop`, `update`, `simulate_system` | controller `rho`, basis `beta`, `setpoint`, `period` (seconds); `u`, `y`, `num_M`, `den_M`, `Ts` for tuning |

The `device` and `terminal` arguments identify the NI device and terminal mode; `com` identifies the Arduino serial port. Typical plot modes are `no`, `realtime` and `end` where accepted. Choose actual channels and units for your hardware, rather than copying default device names blindly.

`PIDControl.update(feedback_value)` returns the control action and error; `DataDrivenController.update(error)` returns one scalar controller sample. See [offline examples](../jupyter_notebooks.md#offline-control-and-filtering-examples) for small reproducible calculations.

## System identification

Set `automatic_prbs=True` to [design a PRBS from a step response](../automatic_prbs.md). For a linear ARX fit, choose `degree=1` and `basis="polynomial"`. See [model settings](../identification_models.md#python-configuration) for a Python example.

The [offline identification notebooks](../jupyter_notebooks.md#offline-system-identification-examples) show how to compare models, compute incremental transfer functions, reload a saved model and evaluate dynamic and static errors without a board.

## Desktop interface

Run `pydaq` in a terminal or call the launcher from Python:

```python
import pydaq

result = pydaq.gui()
```

Importing `pydaq` alone does not load Qt. The return value depends on the session.

- **Standalone script:** execution resumes when the interface closes. The function returns the result of the last session: the `GetData`, `SendData`, `StepResponse`, identified `GetModel`, `PIDControl` (with `time_var` and `data`) or `LQRControl` object, the data-driven dictionary (`result['rho']`, `result['data']`), or `None` if no session finished.
- **Active PySide6 event loop:** the function returns the window immediately. Use `result.fetched_object` to access the latest result. Calling `pydaq.gui()` again brings the same window forward.
- **PyQt5, PyQt6 or PySide2 already loaded:** PYDAQ opens in a separate process to avoid mixing Qt bindings. The function returns a `subprocess.Popen` handle. Experiment objects stay in that process.

Existing scripts using `from pydaq.pydaq_global import PydaqGui` and `PydaqGui()` remain supported.

## Arduino time series

Use `time_var` for raw measurements. Step and identification objects retain the original requested waveform in memory. Read `time.dat`, `output.dat` and `input.dat` together. Step Response records the transition in `timing.json`. System Identification also exports `input_time.dat` for sample-by-sample timing. See [recording conventions](../arduino_firmware.md#reading-a-recording).

## Technical guides

- [Data Acquisition](../data_acquisition_arduino.md) · [NI-DAQ](../data_acquisition_nidaq.md)
- [Signal Generation](../signal_generation_arduino.md) · [NI-DAQ](../signal_generation_nidaq.md)
- [Open-Loop Experiment (Step Response)](../open_loop_experiment_arduino.md) · [NI-DAQ](../open_loop_experiment_nidaq.md)
- [System Identification](../system_identification_arduino.md) · [NI-DAQ](../system_identification_nidaq.md)
- [PID Control](../pid_control_arduino.md) · [LQR Control](../lqr_control_arduino.md) · [Data-Driven Control](../data_driven_control_arduino.md)
- [Performance Benchmark](../performance_benchmark.md) · [Firmware](../arduino_firmware.md) · [Errors](../error_dictionary.md)
