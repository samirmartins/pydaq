---
title: Data-driven control with NI-DAQ
description: Configure NI-DAQ channels and use non-iterative correlation-based tuning
  for data-driven control experiments.
---

# Data-Driven Control with NI-DAQ

**Before you start:** [Configure NI-DAQ](getting_started/nidaq.md). For physical operation, use compatible hardware; for supported offline control, see the simulation guide.

**NOTE 1**: Before using PYDAQ with an NI-DAQ device, make sure that the NI-DAQmx driver is installed and working correctly. Confirm that the device is recognized in NI Measurement & Automation Explorer (NI MAX) and appears in the PYDAQ device selector.

**NOTE 2**: The Data-Driven Control module operates strictly as a Single-Input Single-Output (SISO) system. Therefore, exactly one analog input channel, such as `ai0`, and one analog output channel, such as `ao0`, must be selected.

**NOTE 3**: Before connecting a physical plant, verify the input and output voltage ranges supported by the selected NI-DAQ device, the configured terminal mode, and the signal-conditioning circuit. Software limits do not replace electrical protection.

## Controlling using the Graphical User Interface (GUI)

Using the GUI to perform Data-Driven Control with the Non-iterative Correlation-based Tuning (NCbT) method is straightforward and requires only two lines of code:

```python
from pydaq.pydaq_global import PydaqGui

PydaqGui()
```

After running the code, the GUI will appear. Navigate to the "Data-Driven Control" screen, where the experiment and control-session parameters can be configured.

![Data-driven control NI-DAQ — interface preview](img/data_driven_control_nidaq_gui.png)

## Parameters

- **Simulate**: When this option is enabled, the user can enter a mathematical model of the plant and simulate the complete experiment, from data collection to real-time control.

- **Device**: Select the NI-DAQ device connected to the computer and recognized by NI-DAQmx.

- **Terminal Configuration**: Select the analog-input terminal configuration supported by the device and wiring. The available options are Differential (`Diff`), Referenced Single-Ended (`RSE`), and Non-Referenced Single-Ended (`NRSE`).

- **Setpoint**: Define the desired reference value for the controlled system.

- **Unit** *(optional)*: Define the unit of measurement used for the setpoint and measured output, such as °C, rpm, volts, or amperes.

- **β**: Define the controller structure using a matrix of discrete-time basis functions. Each β represents a basis function of the controller. In the example below, the matrix contains three β functions, corresponding to the proportional, integral, and derivative terms of a PID controller in the discrete-time domain:

![Data-driven control beta function — interface preview](img/data_driven_control_beta_function.png)

- **Reference Model**: Define the desired discrete-time closed-loop behavior of the system using numerator and denominator coefficient matrices.

- **NCbT Data Files**: If data from a previous experiment are already available and the objective is only to validate or prepare the controller-estimation configuration, load the corresponding data files.

  - **`u`**: Input signal applied to the plant.
  - **`y`**: Measured plant output.
  - **`r`**: Reference signal. This file is optional and is used only for closed-loop NCbT data.
  - **`t`**: Time vector.

- **Save Data**: Choose whether the data recorded during the experiment should be saved.

- **Path**: Define the directory where the experiment data will be saved.

## Simulated System

When the "Simulate" option is enabled, the software does not require a physical device. Instead, the user can enter the transfer function of the plant, and PYDAQ will simulate the system response and reproduces all stages of the Data-Driven Control workflow.

This mode is useful for testing the control strategy before applying it to a physical system.

## Data-Driven Control

After configuring the parameters and starting the Data-Driven Control experiment, a new window will open with three tabs:

- **PRBS Experiment**;
- **NCbT**;
- **Real-Time Control**.

### PRBS Experiment

The "PRBS Experiment" tab is used to configure and monitor the open-loop data-collection phase.

The PRBS signal applied to the simulated or physical plant can be configured in this tab, together with the experiment duration and the minimum and maximum voltage limits. The PRBS parameters are similar to those available in the "Get Model" functionality of PYDAQ.

During the experiment, the graph on the right displays the applied excitation signal and the measured plant response. The collection progress and timing information are also updated while the experiment is running.

![Data-driven control PRBS — interface preview](img/data_driven_control_PRBS.png)

### NCbT

The "NCbT" tab allows the user to review the controller-estimation parameters configured in the initial Data-Driven Control screen.

This tab displays the controller basis, reference model, instrument length, and other NCbT settings. The user can also configure the minimum and maximum control limits to ensure that the signal applied to the board and the connected plant remains within a safe operating range.

After the PRBS collection is complete, PYDAQ uses the collected open-loop input and output data to estimate the controller parameters. The resulting \(\rho\) vector is displayed in this tab.

![Data-driven control NCbT NI-DAQ — interface preview](img/data_driven_control_NCbT_nidaq.png)

### Real-Time Control

After the controller parameters have been estimated, PYDAQ automatically constructs the controller and starts the closed-loop control phase.

The setpoint can be changed while the experiment is running. The graph in the upper-right area compares the controlled-system output with the selected setpoint. The graph in the lower-right area displays the control action applied.

![Data-driven control real-time — interface preview](img/data_driven_control_real-time.png)

<span id="example-gif"></span>

## Interface walkthrough

<figure class="demo-media"><video controls preload="none" poster="/img/data_driven_control_PRBS.png" aria-label="Data-driven control with NI-DAQ — illustrative walkthrough"><source src="/img/data_driven_control_nidaq_gif.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>Data-driven control with NI-DAQ — illustrative walkthrough. <a href="/img/data_driven_control_nidaq_gif.mp4">Download video</a></figcaption></figure>

## Data-Driven Control with NI-DAQ (GUI via code)

It is possible to open the Data-Driven Control execution window directly from Python. The following example configures an NI-DAQ device, defines the NCbT, PRBS, and real-time control parameters, and launches the control interface without opening the main PYDAQ GUI.

### Example

```python
import sys

from PySide6.QtWidgets import QApplication
from pydaq.guis.data_driven_control_nidaq_window import (
    Data_Driven_Control_NIDAQ_Window,
)


app = QApplication(sys.argv)
plot_window = Data_Driven_Control_NIDAQ_Window()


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

Opens the Data-Driven Control execution window. Select **Start Complete Cycle** to run:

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
