# PYDAQ Example Notebooks

This directory contains didactic Jupyter notebooks covering every major feature of **PYDAQ** in **offline simulation** and on **Arduino** and **NI-DAQ** boards. To open the desktop interface, run `pydaq` in a terminal or `pydaq.gui()` in Python.

## Offline Simulation (No Hardware Required)

All notebooks in `simulation/` run out of the box on any Python environment with PYDAQ installed (and are automatically verified in CI):

| Notebook | Level | Description |
| --- | --- | --- |
| [example_prbs_and_signals_simulation.ipynb](simulation/example_prbs_and_signals_simulation.ipynb) | Beginner / Intermediate | PRBS generation (`Signal`), `var_tb`, and FFT spectrum analysis |
| [example_digital_filters_simulation.ipynb](simulation/example_digital_filters_simulation.ipynb) | Beginner / Intermediate | FIR (`firwin`) vs. IIR (`butter`) design, `DiscreteFilter`, and magnitude response |
| [example_pid_control_simulation.ipynb](simulation/example_pid_control_simulation.ipynb) | Beginner / Intermediate | P vs. PI vs. PID on a second-order plant |
| [example_lqr_control_simulation.ipynb](simulation/example_lqr_control_simulation.ipynb) | Intermediate | Discrete LQR weighting (`Q`/`R`) and MIMO trajectory tracking with `data/trajectory_test.txt` |
| [example_data_driven_control_simulation.ipynb](simulation/example_data_driven_control_simulation.ipynb) | Intermediate / Advanced | NCbT tuning from open-loop data (`tune_ncbt_open_loop`) and closed-loop check against the reference model |

## Hardware Experiments (Arduino & NI-DAQ)

Most notebooks run on both boards: set `board = "arduino"` or `board = "nidaq"` in the first code cell. PID and data-driven control run their own loop, so they have one notebook per board.

> **Arduino users:** Upload the PYDAQ firmware with **Tools → Hardware Setup** in the desktop interface. Never use `D0` or `D1` (reserved for UART); PWM pins on Arduino Uno are `D3`, `D5`, `D6`, `D9`, `D10`, and `D11`.

The Arduino runs saved in these notebooks use a Mega 2560 with PYDAQ4.1. Connect D9 through a 2 kΩ resistor to A0, and a 22 µF capacitor from A0 to Arduino GND. The acquisition example also reads A1, connected to 3.3 V for the saved run. Set `PYDAQ_ARDUINO_PORT` or edit the port in the notebook before rerunning. The nominal RC time constant is 44 ms.

| Topic | Level | Notebook |
| --- | --- | --- |
| Data acquisition (`GetData`), with an optional digital filter | Beginner | [example_data_acquisition.ipynb](hardware/example_data_acquisition.ipynb) |
| Signal generation (`SendData`) | Beginner | [example_signal_generation.ipynb](hardware/example_signal_generation.ipynb) |
| Step response and Ziegler-Nichols gains (`StepResponse`) | Beginner | [example_step_response.ipynb](hardware/example_step_response.ipynb) |
| System identification (`GetModel` + SysIdentPy) | Intermediate | [example_system_identification.ipynb](hardware/example_system_identification.ipynb) |
| PID control (`PIDControl`) | Intermediate | [Arduino](hardware/example_pid_control_arduino.ipynb) · [NI-DAQ](hardware/example_pid_control_nidaq.ipynb) |
| LQR control (`LQRControl`) | Advanced | [example_lqr_control.ipynb](hardware/example_lqr_control.ipynb) |
| Data-driven control (`DataDrivenControl`, NCbT) | Advanced | [Arduino](hardware/example_data_driven_control_arduino.ipynb) · [NI-DAQ](hardware/example_data_driven_control_nidaq.ipynb) |

## Sample Data

- [data/trajectory_test.txt](data/trajectory_test.txt) — Two-state reference trajectory file used by the LQR tracking examples and GUI.
