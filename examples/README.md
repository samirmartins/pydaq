# PYDAQ Example Notebooks

This directory contains didactic Jupyter notebooks covering every major feature of **PYDAQ** across **offline simulation**, **Arduino**, **NI-DAQ**, and the **Desktop GUI**.

## Desktop GUI

- [example_pydaq_gui.ipynb](example_pydaq_gui.ipynb) — Launch the interface with `pydaq.gui()`, upload Arduino firmware automatically, run sampling benchmarks, and use every operation of the workbench.

## Offline Simulation (No Hardware Required)

All notebooks in `simulation/` run out of the box on any Python environment with PYDAQ installed (and are automatically verified in CI):

| Notebook | Level | Description |
| --- | --- | --- |
| [example_offline_control_and_filtering.ipynb](simulation/example_offline_control_and_filtering.ipynb) | Beginner | Quick 4-in-1 tour: `PIDControl`, `DiscreteFilter`, `LQRControl`, and `DataDrivenController` |
| [example_prbs_and_signals_simulation.ipynb](simulation/example_prbs_and_signals_simulation.ipynb) | Beginner / Intermediate | PRBS generation (`Signal`), `var_tb`, and FFT spectrum analysis |
| [example_digital_filters_simulation.ipynb](simulation/example_digital_filters_simulation.ipynb) | Beginner / Intermediate | FIR (`firwin`) vs. IIR (`butter`) design, `DiscreteFilter`, and magnitude response |
| [example_pid_control_simulation.ipynb](simulation/example_pid_control_simulation.ipynb) | Beginner / Intermediate | P vs. PI vs. PID, anti-windup saturation, and sensor calibration equations |
| [example_lqr_control_simulation.ipynb](simulation/example_lqr_control_simulation.ipynb) | Intermediate | Discrete LQR weighting (`Q`/`R`) and MIMO trajectory tracking with `data/trajectory_test.txt` |
| [example_data_driven_control_simulation.ipynb](simulation/example_data_driven_control_simulation.ipynb) | Intermediate / Advanced | Complete NCbT workflow (`tune_ncbt_open_loop`, equivalent transfer function, closed-loop validation) |

## Hardware Experiments (Arduino & NI-DAQ)

> **Arduino users:** Flash [arduino_code.ino](../pydaq/arduino_code/arduino_code.ino) first (or use **Tools → Hardware Setup** in the desktop interface). Never use `D0` or `D1` (reserved for UART); PWM pins on Arduino Uno are `D3`, `D5`, `D6`, `D9`, `D10`, and `D11`.

| Topic | Level | Arduino | NI-DAQ |
| --- | --- | --- | --- |
| Data Acquisition (`GetData`) | Beginner | [arduino/example_get_data_arduino.ipynb](arduino/example_get_data_arduino.ipynb) | [nidaq/example_get_data_nidaq.ipynb](nidaq/example_get_data_nidaq.ipynb) |
| Digital Filters (FIR / IIR) | Intermediate | [arduino/example_digital_filters_arduino.ipynb](arduino/example_digital_filters_arduino.ipynb) | [nidaq/example_digital_filters_nidaq.ipynb](nidaq/example_digital_filters_nidaq.ipynb) |
| Signal Generation (`SendData`) | Beginner | [arduino/example_send_data_arduino.ipynb](arduino/example_send_data_arduino.ipynb) | [nidaq/example_send_data_nidaq.ipynb](nidaq/example_send_data_nidaq.ipynb) |
| Step Response & PID Tuning (`StepResponse`) | Beginner | [arduino/example_step_response_arduino.ipynb](arduino/example_step_response_arduino.ipynb) | [nidaq/example_step_response_nidaq.ipynb](nidaq/example_step_response_nidaq.ipynb) |
| System Identification (`GetModel` + `SysIdentPy`) | Intermediate | [arduino/example_get_model_arduino.ipynb](arduino/example_get_model_arduino.ipynb) | [nidaq/example_get_model_nidaq.ipynb](nidaq/example_get_model_nidaq.ipynb) |
| PID Control (`PIDControl`) | Intermediate | [arduino/example_pid_control_arduino.ipynb](arduino/example_pid_control_arduino.ipynb) | [nidaq/example_pid_control_nidaq.ipynb](nidaq/example_pid_control_nidaq.ipynb) |
| LQR Control (`LQRControl`) | Advanced | [arduino/example_lqr_control_arduino.ipynb](arduino/example_lqr_control_arduino.ipynb) | [nidaq/example_lqr_control_nidaq.ipynb](nidaq/example_lqr_control_nidaq.ipynb) |
| Data-Driven Control (`DataDrivenControl` / NCbT) | Advanced | [arduino/example_data_driven_control_arduino.ipynb](arduino/example_data_driven_control_arduino.ipynb) | [nidaq/example_data_driven_control_nidaq.ipynb](nidaq/example_data_driven_control_nidaq.ipynb) |

## Sample Data

- [data/trajectory_test.txt](data/trajectory_test.txt) — Two-state reference trajectory file used by the LQR tracking examples and GUI.
