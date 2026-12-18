---
title: Data-Driven Control with NI-DAQ
description: Configure NI-DAQ channels and use non-iterative correlation-based tuning
  for data-driven control experiments.
---

# Data-Driven Control with NI-DAQ

**Before you start:** [Configure NI-DAQ](getting_started/nidaq.md). For physical operation, use compatible hardware; for supported offline control, see the simulation guide.

**NOTE 1**: Before using PYDAQ with an NI-DAQ device, make sure that the NI-DAQmx driver is installed and working correctly. Confirm that the device is recognized in NI Measurement & Automation Explorer (NI MAX) and appears in the PYDAQ device selector.

**NOTE 2**: The Data-Driven Control module operates strictly as a Single-Input Single-Output (SISO) system. Therefore, exactly one analog input channel, such as `ai0`, and one analog output channel, such as `ao0`, must be selected.

**NOTE 3**: Before connecting a physical plant, verify the input and output voltage ranges supported by the selected NI-DAQ device, the configured terminal mode, and the signal-conditioning circuit. Software limits do not replace electrical protection.

## Controlling using the Graphical User Interface (GUI)

For Non-iterative Correlation-based Tuning (NCbT), run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **Data-Driven Control** in the left rail, choose **NI-DAQ** in the device family list at the top and select the device. The form groups the settings under **Operating mode**, **Reference and timing**, **Controller structure** and **Recording**. The footer button reads **Open hardware** or **Open simulation**.

![Data-Driven Control NI-DAQ — interface preview](img/data_driven_control_nidaq_gui.png)

## Parameters

- **Simulation**: When this option is selected, the user can enter a mathematical model of the plant and simulate the complete experiment, from data collection to real-time control.

- **Device**: The device chosen at the top of the window. It must be recognized by NI-DAQmx.

- **Terminal Configuration**: Select the analog-input terminal configuration supported by the device and wiring. The available options are Differential (`Diff`), Referenced Single-Ended (`RSE`), and Non-Referenced Single-Ended (`NRSE`).

- **Setpoint**: Define the desired reference value for the controlled system.

- **Unit** *(optional)*: Define the unit of measurement used for the setpoint and measured output, such as °C, rpm, volts, or amperes.

- **β**: Define the controller structure using a matrix of discrete-time basis functions. Each β represents a basis function of the controller. In the example below, the matrix contains three β functions, corresponding to the proportional, integral, and derivative terms of a PID controller in the discrete-time domain:

![Data-Driven Control beta function — interface preview](img/data_driven_control_beta_function.png)

- **Reference Model**: Define the desired discrete-time closed-loop behavior of the system using numerator and denominator coefficient matrices.

- **NCbT Data Files**: To estimate the controller from an earlier experiment, load its `u` and `y` files, plus `r` for a closed-loop experiment and `t` for its timestamps. **Estimate controller** runs NCbT on them and shows ρ. Without files, it lists the configured structure.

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

It lists the controller basis, reference model, instrument length, and other NCbT settings. The user can also configure the minimum and maximum control limits to ensure that the signal applied to the board and the connected plant remains within a safe operating range. The session summary checks the reference model M(q): it warns when a pole lies outside the unit circle, or when the DC gain M(1) differs from 1 by more than 5%, since the output would then settle away from the reference.

After the PRBS collection is complete, PYDAQ uses the collected open-loop input and output data to estimate the controller parameters. The resulting \(\rho\) vector is listed here.

![Data-Driven Control NCbT NI-DAQ — interface preview](img/data_driven_control_NCbT_nidaq.png)

<span id="real-time-control"></span>

### Closed-loop control

After estimation, PYDAQ builds the controller and starts the closed loop.

The setpoint can be changed while the experiment is running. The graph in the upper-right area compares the controlled-system output with the selected setpoint. The graph in the lower-right area displays the control action applied.

![Data-Driven Control real-time — interface preview](img/data_driven_control_real-time.png)

<span id="example-gif"></span>

## Interface walkthrough

<figure class="demo-media"><video controls preload="none" poster="/img/data_driven_control_PRBS.png" aria-label="Data-Driven Control with NI-DAQ — illustrative walkthrough"><source src="/img/data_driven_control_nidaq_gif.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Data-Driven Control with NI-DAQ — illustrative walkthrough. <a href="/img/data_driven_control_nidaq_gif.mp4">Download video</a></figcaption></figure>

## Data-Driven Control with NI-DAQ (GUI via code)

It is possible to open the Data-Driven Control execution window directly from Python. The following example configures an NI-DAQ device, defines the NCbT, PRBS, and real-time control parameters, and launches the control interface without opening the main PYDAQ GUI.

### Example

```python
import sys

from PySide6.QtWidgets import QApplication
from pydaq.guis.data_driven_control_nidaq_window_dialog import (
    Data_Driven_Control_NIDAQ_Window_Dialog,
)


app = QApplication(sys.argv)
plot_window = Data_Driven_Control_NIDAQ_Window_Dialog()


# 1. Hardware configuration
plot_window.check_board(
    board="nidaq",
    hardware_id="Dev1",
    ai=["ai0"],
    ao=["ao0"],
    terminal="RSE",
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

    # Required by the current interface, but ignored when simulate=False.
    numerator="[1.0]",
    denominator="[1.0, 1.0]",

    setpoint=3.0,
    unit="Voltage (V)",
    period=0.05,

    # Disable automatic data saving.
    path=None,
    save=False,

    # Leave empty to perform a new PRBS experiment.
    u_data_path=None,
    y_data_path=None,
    r_data_path=None,
    t_data_path=None,

    # Discrete-time reference model and NCbT instrument length.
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

- **`board`**: Hardware type. Use `"nidaq"` for this workflow.
- **`hardware_id`**: Name of the NI-DAQ device configured in NI MAX, such as `"Dev1"`.
- **`ai` / `ao`**: Single-element lists defining the analog input and analog output channels. In this example, `ai0` measures the plant output and `ao0` applies the excitation and control action.
- **`terminal`**: Analog-input terminal configuration. Common options are `"RSE"`, `"Diff"`, and `"NRSE"`.
- **`simulate`**: Set to `False` to use the physical NI-DAQ device and connected plant.

##### `set_parameters()`

This method configures the NCbT and control parameters.

- **`rho`**: Initial controller parameters. Use `None` to estimate them from a new PRBS experiment.
- **`beta`**: Discrete-time controller basis.
- **`numerator` / `denominator`**: Simulated-plant fields required by the current interface but ignored when `simulate=False`.
- **`setpoint` / `period`**: Desired output and sampling period.
- **`num_M` / `den_M`**: Discrete-time reference model.
- **`l`**: NCbT instrument length.
- **`path` / `save`**: Output directory and data-saving option.
- **Data paths**: Leave as `None` to perform a new PRBS collection.

##### PRBS and control parameters

The example uses a 20-second PRBS experiment from `0 V` to `4 V`, followed by a 30-second control experiment. The analog-output control action is constrained between `0 V` and `4 V`.

##### `exec()`

Opens the Data-Driven Control execution window. Select **Start complete cycle** to run:

```text
PRBS collection
→ NCbT estimation
→ Controller construction
→ Real-time control
```

#### Summary of Execution

- **`check_board()`**: Selects NI-DAQ and configures the device, channels, and terminal mode.
- **`set_parameters()`**: Sets the controller structure, reference model, setpoint, sampling period, and saving options.
- **PRBS configuration**: Defines the excitation signal and collection duration.
- **Control configuration**: Defines the analog-output limits and control duration.
- **`exec()`**: Opens the Data-Driven Control execution window.

## Expected results

Inspect the excitation data, tuned coefficients and tracking response. Confirm the controller basis, reference model, and simulation or device configuration before relying on the result.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)

## Recording times
> With [hardware input timing](get_data_nidaq.md#feedback-clocks), both phases use DAQmx scan times in place of host read completion. Check `strategy` separately for each phase. The host timing convention follows below.

Collection and control each have a separate clock in seconds. `collection_time.dat` and `control_time.dat` record read completion. `collection_write_time.dat` and `control_write_time.dat` record the preceding write. `control_action.dat` contains the action sent before each reading. The command calculated for the next cycle is in `requested_control.dat`. The other files are `collection_input.dat`, `collection_output.dat`, `reference.dat` and `measurement.dat`, the same names Arduino uses. Releases up to 0.0.7 saved these files as `tc`, `uc`, `yc`, `tt`, `rr`, `yt` and `ut`, and stored the next command in `ut.dat`. `timing.json` describes each phase. Offline simulation uses the configured discrete time step. See [NI timestamps](get_data_nidaq.md#reading-ni-timestamps).
