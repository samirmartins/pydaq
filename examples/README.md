# PYDAQ Example Notebooks

This directory contains didactic Jupyter notebooks covering every major feature of **PYDAQ** in **offline simulation** and on **Arduino** and **NI-DAQ** boards. To open the desktop interface, run `pydaq` in a terminal or `pydaq.gui()` in Python.

## Offline Simulation (No Hardware Required)

Install PYDAQ 0.0.9 and Matplotlib in your Jupyter environment. The test suite runs every notebook in `simulation/` without a board.

| Notebook | Level | Description |
| --- | --- | --- |
| [example_prbs_and_signals_simulation.ipynb](simulation/example_prbs_and_signals_simulation.ipynb) | Beginner / Intermediate | PRBS generation (`Signal`), `var_tb`, and FFT spectrum analysis |
| [example_digital_filters_simulation.ipynb](simulation/example_digital_filters_simulation.ipynb) | Beginner / Intermediate | FIR (`firwin`) vs. IIR (`butter`) design, `DiscreteFilter`, and magnitude response |
| [example_excitation_design_simulation.ipynb](simulation/example_excitation_design_simulation.ipynb) | Intermediate | Design a PRBS for an RC circuit and compare its spectrum with a chirp. |
| [example_excitation_comparison_simulation.ipynb](simulation/example_excitation_comparison_simulation.ipynb) | Intermediate | Compare seven signals, their spectra and the test errors of the fitted models. |
| [example_arx_simulation.ipynb](simulation/example_arx_simulation.ipynb) | Intermediate | Compare lag limits, obtain H(z) and H(s), then reload a saved `.syspy` model and reproduce its forecast. |
| [example_advanced_identification_simulation.ipynb](simulation/example_advanced_identification_simulation.ipynb) | Advanced | Compare FROLS, AOLS, AIC, BIC, ridge regression and Fourier features on the same record. |
| [example_pareto_simulation.ipynb](simulation/example_pareto_simulation.ipynb) | Advanced | Compare MERR and AILS Pareto fronts and score one model on reserved test data. |
| [example_pid_control_simulation.ipynb](simulation/example_pid_control_simulation.ipynb) | Beginner / Intermediate | P vs. PI vs. PID on a second-order plant |
| [example_lqr_control_simulation.ipynb](simulation/example_lqr_control_simulation.ipynb) | Intermediate | Discrete LQR weighting (`Q`/`R`) and MIMO trajectory tracking with `data/trajectory_test.txt` |
| [example_data_driven_control_simulation.ipynb](simulation/example_data_driven_control_simulation.ipynb) | Intermediate / Advanced | NCbT tuning from open-loop data (`tune_ncbt_open_loop`) and closed-loop check against the reference model |

## Hardware Experiments (Arduino & NI-DAQ)

Set `board = "arduino"` or `board = "nidaq"` in the first code cell of each hardware notebook.

> **Arduino users:** Upload the PYDAQ firmware with **Tools → Hardware Setup** in the desktop interface. Never use `D0` or `D1` (reserved for UART); PWM pins on Arduino Uno are `D3`, `D5`, `D6`, `D9`, `D10`, and `D11`.

The Arduino runs saved in these notebooks use a Mega 2560 with PYDAQ4.1. Connect D9 through a 2 kΩ resistor to A0, and a 22 µF capacitor from A0 to Arduino GND. The acquisition example also reads A1, connected to 3.3 V for the saved run. Set `PYDAQ_ARDUINO_PORT` or edit the port in the notebook before rerunning. The nominal RC time constant is 44 ms.

| Topic | Level | Notebook |
| --- | --- | --- |
| Data acquisition, with an optional digital filter | Beginner | [example_data_acquisition.ipynb](hardware/example_data_acquisition.ipynb) |
| Signal generation | Beginner | [example_signal_generation.ipynb](hardware/example_signal_generation.ipynb) |
| Step response and Ziegler-Nichols gains | Beginner | [example_step_response.ipynb](hardware/example_step_response.ipynb) |
| System identification with manual or automatic PRBS | Intermediate | [example_system_identification.ipynb](hardware/example_system_identification.ipynb) |
| Live identification with a rolling window | Advanced | [example_live_identification.ipynb](hardware/example_live_identification.ipynb) |
| PID control | Intermediate | [example_pid_control.ipynb](hardware/example_pid_control.ipynb) |
| LQR control | Advanced | [example_lqr_control.ipynb](hardware/example_lqr_control.ipynb) |
| Data-driven control (NCbT) and PRBS design | Advanced | [example_data_driven_control.ipynb](hardware/example_data_driven_control.ipynb) |

## Sample Data

- [data/trajectory_test.txt](data/trajectory_test.txt) — Two-state reference trajectory file used by the LQR tracking examples and GUI.
