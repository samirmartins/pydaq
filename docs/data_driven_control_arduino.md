---
title: Data-Driven Control with Arduino
description: Collect PRBS excitation data, tune a fixed-structure controller with
  NCbT, and run a control session with Arduino.
---

# Data-Driven Control with Arduino

**Before you start:** [Configure Arduino](getting_started/arduino.md). For physical operation, use compatible hardware; for supported offline control, see the simulation guide.

**NOTE 1**: Before using PYDAQ with an Arduino board, make sure that the board is recognized by the operating system as a USB/serial device. If the COM port does not appear in PYDAQ, install the required USB driver for the board, such as the Arduino IDE drivers or the CH340/CH341 driver for compatible boards, and reconnect the device.

**NOTE 2**: To acquire or send data using an Arduino board, the unified firmware available in https://github.com/samirmartins/pydaq/tree/main/pydaq/arduino_code must first be uploaded to the Arduino. This firmware handles communication through the PYDAQ serial CSV protocol.

The Data-Driven Control module operates strictly as a Single-Input Single-Output (SISO) system. Therefore, exactly one analog input channel, such as `A0`, and one digital PWM output channel, such as `D3`, must be selected.

**NOTE 3**: PYDAQ is configured to use a 10-bit ADC resolution and an input range from 0 V to 5 V. To change these settings, the user can modify the following variables:

```python
self.arduino_ai_bits = 10
self.ard_ai_max = 5
self.ard_ai_min = 0
```

## Controlling using the Graphical User Interface (GUI)

For Non-iterative Correlation-based Tuning (NCbT), run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **Data-Driven Control** in the left rail, choose **Arduino** in the device family list at the top and select the serial port. The form groups the settings under **Operating mode**, **Reference and timing**, **Controller structure** and **Recording**. The footer button reads **Open hardware** or **Open simulation**.

![Data-Driven Control Arduino — interface preview](img/data_driven_control_arduino_gui.png)

## Parameters

- **Simulation**: When this option is selected, the user can enter a mathematical model of the plant and simulate the complete experiment, from data collection to real-time control.

- **Device**: The serial port chosen at the top of the window.

- **Setpoint**: Define the desired reference value for the controlled system.

- **Unit** *(optional)*: Define the unit of measurement used for the setpoint and measured output, such as °C, rpm, volts, or amperes.

- **β**: Define the controller structure using a matrix of discrete-time basis functions. Each β represents a basis function of the controller. In the example below, the matrix contains three β functions, corresponding to the proportional, integral, and derivative terms of a PID controller in the discrete-time domain:

![Data-Driven Control beta function — interface preview](img/data_driven_control_beta_function.png)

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

The footer button opens the cycle window. **Start complete cycle** runs three phases in order, each on its own tab:

- **01 PRBS collection**;
- **02 NCbT estimation**;
- **03 Closed-loop control**.

**Stop** ends the cycle and **Close** returns to the main window.

<span id="prbs-experiment"></span>

### PRBS collection

This phase configures and monitors the open-loop data collection.

The PRBS signal applied to the simulated or physical plant is configured here, together with the experiment duration and the minimum and maximum voltage limits. The PRBS parameters are the same as in **System Identification**.

During the experiment, the graph on the right displays the applied excitation signal and the measured plant response. The collection progress and timing information are also updated while the experiment is running.

![Data-Driven Control PRBS — interface preview](img/data_driven_control_PRBS.png)

<span id="ncbt"></span>

### NCbT estimation

This phase shows the estimation settings chosen in the main window.

It lists the controller basis, reference model, instrument length, and other NCbT settings. The user can also configure the minimum and maximum control limits to ensure that the signal applied to the Arduino and the connected plant remains within a safe operating range. The session summary checks the reference model M(q): it warns when a pole lies outside the unit circle, or when the DC gain M(1) differs from 1 by more than 5%, since the output would then settle away from the reference.

After the PRBS collection is complete, PYDAQ uses the collected open-loop input and output data to estimate the controller parameters. The resulting \(\rho\) vector is listed here.

![Data-Driven Control NCbT Arduino — interface preview](img/data_driven_control_NCbT_arduino.png)

<span id="real-time-control"></span>

### Closed-loop control

After estimation, PYDAQ builds the controller and starts the closed loop.

The setpoint can be changed while the experiment is running. The graph in the upper-right area compares the controlled-system output with the selected setpoint. The graph in the lower-right area displays the control action applied.

![Data-Driven Control real-time — interface preview](img/data_driven_control_real-time.png)

<span id="example-gif"></span>

## Interface walkthrough

<figure class="demo-media"><video controls preload="none" poster="/img/data_driven_control_PRBS.png" aria-label="Data-Driven Control with Arduino — illustrative walkthrough"><source src="/img/data_driven_control_arduino_gif.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Data-Driven Control with Arduino — illustrative walkthrough. <a href="/img/data_driven_control_arduino_gif.mp4">Download video</a></figcaption></figure>

## Data-Driven Control with Arduino (GUI via code)

It is possible to open the Data-Driven Control execution window directly from Python. The following example connects to an Arduino board, configures the NCbT, PRBS, and real-time control parameters, and launches the control interface without opening the main PYDAQ GUI.

### Example

```python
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
    ao=["D3"],
    terminal=None,
    simulate=False,
)


# 2. Controller and experiment parameters
plot_window.set_parameters(
    rho=None,
    beta=[
        ([1], [1, -1]),
        ([0, 1], [1, -1]),
        ([0, 0, 1], [1, -1]),
    ],
    numerator="[1.0]",
    denominator="[1.0, 1.0]",
    setpoint=3.0,
    unit="Voltage (V)",
    equationvu="1*x",
    equationuv="1*x",
    period=0.05,
    path=None,
    save=False,
    u_data_path=None,
    y_data_path=None,
    r_data_path=None,
    t_data_path=None,
    num_M=[0, 0.0327838995],
    den_M=[1, -0.9672161005],
    l=20,
)


# 3. PRBS parameters
plot_window.spin_prbs_bits.setValue(6)
plot_window.spin_prbs_seed.setValue(101)
plot_window.spin_var_tb.setValue(8)
plot_window.spin_collection_time.setValue(20.0)
plot_window.spin_vmin.setValue(0.0)
plot_window.spin_vmax.setValue(4.0)


# 4. Real-time control parameters
plot_window.spin_umin.setValue(0.0)
plot_window.spin_umax.setValue(4.0)
plot_window.spin_control_time.setValue(30.0)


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

- **`rho`**: Initial controller parameters. Use `None` to estimate them from a new PRBS experiment.
- **`beta`**: Discrete-time controller basis.
- **`numerator` / `denominator`**: Simulated-plant fields required by the current interface, but ignored when `simulate=False`.
- **`setpoint` / `period`**: Desired output and sampling period.
- **`num_M` / `den_M`**: Discrete-time reference model.
- **`l`**: NCbT instrument length.
- **`path` / `save`**: Output directory and data-saving option.
- **Data paths**: Leave as `None` to perform a new PRBS collection.

##### PRBS and control parameters

The example uses a 20-second PRBS experiment from `0 V` to `4 V`, followed by a 30-second control experiment with the control action limited to the same range.

##### `exec()`

Opens the Data-Driven Control execution window. Select **Start complete cycle** to run:

```text
PRBS collection
→ NCbT estimation
→ Controller construction
→ Real-time control
```

#### Summary of Execution

- **`check_board()`**: Selects Arduino and configures the serial port and channels.
- **`set_parameters()`**: Sets the controller structure, reference model, setpoint, sampling period, and saving options.
- **PRBS configuration**: Defines the excitation signal and collection duration.
- **Control configuration**: Defines the action limits and control duration.
- **`exec()`**: Opens the Data-Driven Control execution window.

## Expected results

Inspect the excitation data, tuned coefficients and tracking response. Confirm the controller basis, reference model, and simulation or device configuration before relying on the result.

On Arduino, `collection_time.dat` and `control_time.dat` each start at their phase’s first ADC reading. The two origins are recorded separately in `timing.json`. With S1, `collection_write_time.dat` and `control_write_time.dat` record the confirmed PWM writes before the scans. The applied voltage is the equivalent of the quantized duty cycle.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
