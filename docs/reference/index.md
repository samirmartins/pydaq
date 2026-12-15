---
title: Core Python API
description: Find public PYDAQ classes, entry points and essential parameters for acquisition, generation, identification and control.
---
# Core Python API

The Python API and desktop GUI use the same library. Hardware calls require a configured device; parameters shown are drawn from the current development source. Use the documentation corresponding to your installed release.

| Class / import module | Main method | Essential settings |
| --- | --- | --- |
| `GetData` · `pydaq.get_data` | `get_data_arduino`, `get_data_nidaq` | `channels`, `ts` (seconds), `session_duration` (seconds), `save`, `plot_mode`; optional `filter_coefs` |
| `SendData` · `pydaq.send_data` | `send_data_arduino`, `send_data_nidaq` | `data`, `channels`, `ts`, output limits `ao_min` and `ao_max` |
| `StepResponse` · `pydaq.step_response` | `step_response_arduino`, `step_response_nidaq` | `ao_channels`, `ai_channels`, `step_time` (seconds), `step_min`, `step_max`, `ts` |
| `GetModel` · `pydaq.get_model` | `get_model_arduino`, `get_model_nidaq` | `degree`, `out_lag`, `inp_lag`, `prbs_bits`, `var_tb`, `ts`, `estimator` |
| `PIDControl` · `pydaq.pid_control` | `update`, `simulate_system`, hardware control methods | `Kp`, `Ki`, `Kd`, `setpoint`, `period` (seconds) |
| `LQRControl` · `pydaq.lqr_control` | `simulate_lqr`, `lqr_control_arduino`, `lqr_control_nidaq` | `ts`, `session_duration`, discrete matrices set on the instance; use NumPy arrays for A, B, Q and R |
| `DataDrivenControl` · `pydaq.data_driven_control` | `tune_ncbt_open_loop`, `update`, `simulate_system` | controller `rho`, basis `beta`, `setpoint`, `period` (seconds); `u`, `y`, `num_M`, `den_M`, `Ts` for tuning |

The `device` and `terminal` arguments identify the NI device and terminal mode; `com` identifies the Arduino serial port. Typical plot modes are `no`, `realtime` and `end` where accepted. Choose actual channels and units for your hardware, rather than copying default device names blindly.

`PIDControl.update(feedback_value)` returns the control action and error; `DataDrivenController.update(error)` returns one scalar controller sample. See [offline examples](../jupyter_notebooks.md#offline-control-and-filtering-examples) for small reproducible calculations.

## Technical guides

- [Acquisition](../get_data_arduino.md) · [NI-DAQ](../get_data_nidaq.md)
- [Signal generation](../send_data_arduino.md) · [NI-DAQ](../send_data_nidaq.md)
- [Step response](../step_response_arduino.md) · [NI-DAQ](../step_response_nidaq.md)
- [Identification](../get_model_arduino.md) · [NI-DAQ](../get_model_nidaq.md)
- [PID](../pid_control_arduino.md) · [LQR](../lqr_control_arduino.md) · [Data-driven control](../data_driven_control_arduino.md)
- [Sampling and benchmarking](../benchmarking.md) · [Firmware](../arduino_firmware.md) · [Errors](../error_dictionary.md)
