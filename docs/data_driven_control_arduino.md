---
title: Data-Driven Control with Arduino
description: Collect PRBS excitation data, tune a fixed-structure controller with
  NCbT, and run a control session with Arduino.
---

# Data-Driven Control with Arduino

**Before you start:** [Configure Arduino and upload the firmware](getting_started/arduino.md). For physical operation, use compatible hardware; for supported offline control, see the simulation guide.

The Data-Driven Control module operates strictly as a Single-Input Single-Output (SISO) system. Therefore, exactly one analog input channel, such as `A0`, and one digital PWM output channel, such as `D3`, must be selected.

**Note:** PYDAQ converts Arduino readings with a 10-bit ADC resolution and a 0 V to 5 V input range.

## Controlling using the Graphical User Interface (GUI)

For Non-iterative Correlation-based Tuning (NCbT), run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **Data-Driven Control** in the left rail, choose **Arduino** and select the serial port. **Session** contains the operating mode, setpoint, sample period and channels. Expand **Controller design** to edit the reference model and controller basis. Use **Recording** to choose where to save the run or **Estimate from recorded data** to use an existing recording. The footer opens the cycle for the selected mode.

![Arduino DDC session setup on the RC bench](img/data_driven_control_arduino_gui.png)

## Parameters

- **Simulation**: When this option is selected, the user can enter a mathematical model of the plant and simulate the complete experiment, from data collection to real-time control.

- **Device**: The serial port chosen at the top of the window.

- **Setpoint**: Define the desired reference value for the controlled system.

- **Sample period**: Set it on this screen. The cycle header displays the same period, which is used for PRBS collection, NCbT estimation and closed-loop control. Estimation from recorded data also uses the period set on this screen.

- **Unit** *(optional)*: Define the unit of measurement used for the setpoint and measured output, such as °C, rpm, volts, or amperes.

- **β**: Define the controller structure using a matrix of discrete-time basis functions. Each β represents a basis function of the controller. In the example below, from the Arduino RC experiment, the matrix contains six β functions, \(q^{-i}/(1 - q^{-1})\) for \(i = 0, \dots, 5\):

![Six basis functions used for the RC bench experiment](img/data_driven_control_beta_function_arduino.png)

- **Reference Model**: Define the desired discrete-time closed-loop behavior of the system using numerator and denominator coefficient matrices.

- **NCbT Data Files**: To estimate the controller from an earlier experiment, load its data files. **Estimate controller** shows the resulting ρ.

    - **`u`**: Input signal applied to the plant.
    - **`y`**: Measured plant output.
    - **`r`**: Reference signal. This file is optional and is used only for closed-loop NCbT data.
    - **`t`**: Time vector.

- **Save Data**: Choose whether the data recorded during the experiment should be saved.

- **Path**: Define the directory where the experiment data will be saved.

## Simulated System

When **Simulation** is selected, the software does not require a physical device. Instead, the user can enter the transfer function of the plant, and PYDAQ will simulate the system response and reproduces all stages of the Data-Driven Control workflow.

This mode is useful for testing the control strategy before applying it to a physical system.

## Data-Driven Control

Set the device, channels, controller design and recording destination in the main window before opening the cycle. The cycle window shows the selected hardware and the recording destination or **Save data off**.

**Start complete cycle** collects the selected open-loop excitation, estimates the controller and starts closed-loop control after successful estimation. The collection tab is followed by **02 Closed-loop control**. See [Excitation signals](excitation_signals.md) for signal selection, parameter previews and recording formats.

**Stop** ends the cycle and **Close** returns to the main window.

<span id="prbs-experiment"></span>

### PRBS collection

See [Automatic PRBS design](automatic_prbs.md) for step-based configuration.

This phase configures and monitors the open-loop data collection.

Set the number of bits, seed, `Tb_var` in samples, collection duration and the two excitation levels.

On Arduino hardware, the PRBS **Minimum** and **Maximum** are equivalent PWM voltages. The separate **Control limits** on this tab bound the output in both collection and closed-loop control. PYDAQ applies those limits, then rounds `255 × voltage / 5` to a PWM count. The **PWM levels** row shows the resulting counts and duty cycles. For example, 0 V and 2.5 V give counts 0 and 128 when the control limits allow both levels. On the 5 V RC bench, the pin switches between approximately 0 V and 5 V and the RC smooths the pulses.

During the experiment, the graph on the right displays the applied excitation signal and the measured plant response. The collection progress and timing information are also updated while the experiment is running.

![Arduino RC bench collection replayed in the current layout, showing applied PWM levels and control limits](img/data_driven_control_PRBS_arduino.png)

<span id="ncbt"></span>

### NCbT estimation

PYDAQ estimates the controller from the collected open-loop input and output data. The cycle stays on the PRBS tab during estimation and shows any estimation error in the status line.

The main-window summary checks the reference model M(q). It flags a pole outside the unit circle or a DC gain M(1) more than 5% away from unity.

<span id="real-time-control"></span>

### Closed-loop control

When estimation succeeds, PYDAQ opens **02 Closed-loop control**. **Estimated controller** shows \(\rho\), the number of samples used, the estimation time and the design status. Expand **Controller settings** to inspect the reference model, basis and instrument length used by the cycle.

During the run, enter a new **Setpoint** and select **Apply**. The upper plot compares the measured output with the reference. The lower plot shows the applied control action.

![Arduino RC bench recording showing three setpoints and the estimated controller in the current layout](img/data_driven_control_real-time_arduino.png)

<span id="example-gif"></span>

## Interface walkthrough

<figure class="demo-media"><video controls preload="none" poster="/img/data_driven_control_PRBS_arduino.png" aria-label="Data-Driven Control with Arduino — walkthrough with recorded bench data"><source src="/img/data_driven_control_arduino_gif.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Replay of an Arduino RC bench run showing PRBS collection, NCbT estimation and closed-loop setpoint changes. <a href="/img/data_driven_control_arduino_gif.mp4">Download video</a></figcaption></figure>

## Data-Driven Control with Arduino (GUI via code)

It is possible to open the Data-Driven Control execution window directly from Python. The following example connects to an Arduino board, configures the NCbT, PRBS, and real-time control parameters, and launches the control interface without opening the main PYDAQ GUI.

### Example

```python
from math import exp
import sys

from PySide6.QtWidgets import QApplication
from pydaq.guis.data_driven_control_window_dialog import (
    Data_Driven_Control_Window_Dialog,
)


app = QApplication(sys.argv)
plot_window = Data_Driven_Control_Window_Dialog()


# 1. Hardware configuration
plot_window.check_board(
    board="arduino",
    hardware_id="COM7",
    ai=["A0"],
    ao=["D9"],
    terminal=None,
    simulate=False,
)


# 2. Controller and experiment parameters
period = 0.01
reference_pole = exp(-period / 0.03)
plot_window.set_parameters(
    rho=None,  # not used: the cycle estimates rho from its own PRBS collection
    beta=[([0] * delay + [1], [1, -1]) for delay in range(6)],
    numerator="[1.0]",
    denominator="[1.0, 1.0]",
    setpoint=1.5,
    unit="Voltage (V)",
    equationvu="1*x",
    equationuv="1*x",
    period=period,
    path=None,
    save=False,
    num_M=[0, 1 - reference_pole],
    den_M=[1, -reference_pole],
    l=20,
)


# 3. PRBS parameters
plot_window.spin_prbs_bits.setValue(9)
plot_window.spin_prbs_seed.setValue(101)
plot_window.spin_var_tb.setValue(2)
plot_window.spin_collection_time.setValue(15.3)
plot_window.spin_vmin.setValue(0.5)
plot_window.spin_vmax.setValue(4.5)


# 4. Real-time control parameters
plot_window.spin_umin.setValue(0.0)
plot_window.spin_umax.setValue(5.0)
plot_window.spin_control_time.setValue(6.0)


# 5. Launch the application
plot_window.exec()
```

#### Understanding the Methods

##### `check_board()`

This method configures the hardware used by the experiment.

- **`board`**: Hardware type. Use `"arduino"` for this workflow.
- **`hardware_id`**: Arduino serial port, such as `"COM7"` on Windows.
- **`ai` / `ao`**: Single-element lists defining the analog input and PWM output channels.
- **`simulate`**: Set to `False` to use the physical Arduino and connected plant.

##### `set_parameters()`

This method configures the NCbT and control parameters.

- **`rho`**: Not used by this window. **Start complete cycle** always collects PRBS data and estimates ρ. To estimate ρ from recorded files, use **Estimate controller** in the main window.
- **`beta`**: Discrete-time controller basis.
- **`numerator` / `denominator`**: Simulated-plant fields required by the current interface, but ignored when `simulate=False`.
- **`setpoint` / `period`**: Desired output and sampling period.
- **`num_M` / `den_M`**: Discrete-time reference model.
- **`l`**: NCbT instrument length.
- **`path` / `save`**: Output directory and data-saving option.

##### PRBS and control parameters

The example collects 15.3 s of PRBS data at equivalent levels of 0.5 V and 4.5 V, then runs closed-loop control for 6 s with output limits of 0 V and 5 V. To reproduce the tracking plot, start at 1.5 V and apply setpoints of 3.5 V and 2.5 V at approximately 2 s and 4 s of closed-loop control.

##### `exec()`

Opens the Data-Driven Control execution window. Select **Start complete cycle** to run:

```text
PRBS collection
→ NCbT estimation
→ Controller construction
→ Real-time control
```

<span id="summary-of-execution"></span>

## Expected results

Inspect the excitation data, tuned coefficients and tracking response. Confirm the controller basis, reference model, and simulation or device configuration before relying on the result.

**On the PYDAQ test bench** (Arduino Mega, `D9` → 2 kΩ → `A0` with 22 µF to ground, τ ≈ 46 ms), this run recorded 1,531 PRBS samples and 601 closed-loop samples. The closed loop matched the reference model with a 97.1% fit and at most 4.3% overshoot.

### Saved files

- `prbs.dat` contains the acquisition time, applied excitation in volts, and measured response.
- `measurement.dat` contains the closed-loop setpoint and measured response.
- `control_action.dat` contains the controller output before saturation and the applied action. On hardware the applied action is saved as a PWM count (0–255), equivalent to `5 × count / 255` volts. In simulation it is saved in volts.
- `time.dat` contains the closed-loop measurement times in seconds. Its rows align with both closed-loop files. It is empty if control did not start.
- `timing.json` contains the separate time origins for both phases, the controller basis β and coefficients ρ, and timing diagnostics. With S1, `collection.output_events_us` and `control.output_events_us` contain confirmed PWM write events in microseconds.

To estimate from a saved PRBS run, select `prbs.dat` for **u** and leave **y** blank. PYDAQ reads the applied voltage, response, and time from that file. For closed-loop data, select `control_action.dat` for **u**, `measurement.dat` for **y** and **r**, and `time.dat` for **t**. PYDAQ converts PWM counts to volts on import. Individual vector files from earlier runs remain supported.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
