---
title: Data-Driven Control with NI-DAQ
description: Configure NI-DAQ channels and use non-iterative correlation-based tuning
  for data-driven control experiments.
---

# Data-Driven Control with NI-DAQ

**Before you start:** [Install NI-DAQmx and configure the device](getting_started/nidaq.md). For physical operation, use compatible hardware; for supported offline control, see the simulation guide.

**Note:** The Data-Driven Control module operates strictly as a Single-Input Single-Output (SISO) system. Therefore, exactly one analog input channel, such as `ai0`, and one analog output channel, such as `ao0`, must be selected.

**Note:** Before connecting a physical plant, verify the input and output voltage ranges supported by the selected NI-DAQ device, the configured terminal mode, and the signal-conditioning circuit. Software limits do not replace electrical protection.

## Controlling using the Graphical User Interface (GUI)

For Non-iterative Correlation-based Tuning (NCbT), run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **Data-Driven Control** in the left rail, choose **NI-DAQ** and select the device. **Session** contains the operating mode, setpoint, sample period, channels and terminal configuration. Expand **Controller design** to edit the reference model and controller basis. Set the destination in **Recording** and open the cycle for the selected mode.

![Data-Driven Control NI-DAQ — interface preview](img/data_driven_control_nidaq_gui.png)

## Parameters

- **Simulation**: When this option is selected, the user can enter a mathematical model of the plant and simulate the complete experiment, from data collection to real-time control.

- **Device**: The device chosen at the top of the window. It must be recognized by NI-DAQmx.

- **Terminal Configuration**: Select the analog-input terminal configuration supported by the device and wiring. The available options are Differential (`Diff`), Referenced Single-Ended (`RSE`), and Non-Referenced Single-Ended (`NRSE`). The input list offers only the channels that accept the selected configuration.

- **Setpoint**: Define the desired reference value for the controlled system.

- **Unit** *(optional)*: Define the unit of measurement used for the setpoint and measured output, such as °C, rpm, volts, or amperes.

- **β**: Define the controller structure using a matrix of discrete-time basis functions. Each β represents a basis function of the controller. In the example below, the matrix contains three β functions, corresponding to the proportional, integral, and derivative terms of a PID controller in the discrete-time domain:

![Data-Driven Control beta function — interface preview](img/data_driven_control_beta_function.png)

- **Reference Model**: Define the desired discrete-time closed-loop behavior of the system using numerator and denominator coefficient matrices in ascending powers of $q^{-1}$ (for example, `num_M = [0, 0.2, 0]`, `den_M = [1, -1.2, 0.4]` for unit delay and unit DC gain).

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

The cycle window shows the selected device, channels, terminal configuration, sample period and recording destination or **Save data off**. To change them, return to the main window.

**Start complete cycle** collects the selected open-loop excitation, estimates the controller and starts closed-loop control after successful estimation. The collection tab is followed by **02 Closed-loop control**. See [Excitation signals](excitation_signals.md) for signal selection, parameter previews and recording formats.

**Stop** ends the cycle and **Close** returns to the main window. A stopped cycle keeps its partial data, and the main window reports **Session cancelled** with the samples of each phase.

<span id="prbs-experiment"></span>

### PRBS collection

See [Automatic PRBS design](automatic_prbs.md) for step-based configuration.

This phase configures and monitors the open-loop data collection.

Configure the PRBS duration and its two voltage levels here. The separate **Control limits** on this tab bound the output during both PRBS collection and closed-loop control.

During the experiment, the graph on the right displays the applied excitation signal (plotted in zero-order-hold step mode) and the measured plant response. The collection progress and timing information are also updated while the experiment is running.

![NI-DAQ simulation showing PRBS collection and control limits](img/data_driven_control_PRBS.png)

<span id="ncbt"></span>

### NCbT estimation

PYDAQ estimates the controller from the collected open-loop input and output data. The cycle stays on the PRBS tab during estimation and shows any estimation error in the status line.

The main-window summary checks the reference model M(q). It flags a pole outside the unit circle or a DC gain M(1) more than 5% away from unity.

<span id="real-time-control"></span>

### Closed-loop control

When estimation succeeds, PYDAQ opens **02 Closed-loop control**. **Estimated controller** shows \(\rho\), the number of samples used, the estimation time and the design status. Expand **Controller settings** to inspect the reference model, basis and instrument length used by the cycle.

The setpoint can be changed while the experiment is running. The graph in the upper-right area compares the controlled-system output with the selected setpoint. The graph in the lower-right area displays the control action applied.

![NI-DAQ simulation showing closed-loop tracking and the estimated controller](img/data_driven_control_real-time.png)

<span id="example-gif"></span>

## Interface walkthrough

<figure class="demo-media"><video controls preload="none" poster="/img/data_driven_control_PRBS.png" aria-label="Data-Driven Control with NI-DAQ — illustrative walkthrough in simulation mode"><source src="/img/data_driven_control_nidaq_gif.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>NI-DAQ simulation showing PRBS collection, NCbT estimation and closed-loop tracking as the setpoint changes. <a href="/img/data_driven_control_nidaq_gif.mp4">Download video</a></figcaption></figure>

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


# 1. Device, controller and reference model
plot_window.set_parameters(
    device="Dev1",
    ai="Dev1/ai0",
    ao="Dev1/ao0",
    terminal="RSE",
    Ts=0.05,
    sp=3.0,
    beta=[
        ([1], [1, -1]),
        ([0, 1], [1, -1]),
        ([0, 0, 1], [1, -1]),
    ],
    numM=[0, 0.0327838995],
    denM=[1, -0.9672161005],
    l=20,
    simulate=False,
    pn="[0, 0.1]",  # simulated plant, used only when simulate=True
    pd="[1, -0.9]",
    path="",
    save=False,
)


# 2. PRBS parameters
plot_window.spin_prbs_bits.setValue(6)
plot_window.spin_prbs_seed.setValue(101)
plot_window.spin_var_tb.setValue(8)
plot_window.spin_collection_time.setValue(20.0)
plot_window.spin_vmin.setValue(0.0)
plot_window.spin_vmax.setValue(4.0)


# 3. Real-time control parameters
plot_window.spin_umin.setValue(0.0)
plot_window.spin_umax.setValue(4.0)
plot_window.spin_control_time.setValue(30.0)


# 4. Launch the application
plot_window.exec()
```

#### Understanding the Methods

##### `set_parameters()`

This method configures the hardware, the controller and the reference model.

- **`device`**: Name of the NI-DAQ device configured in NI MAX, such as `"Dev1"`.
- **`ai` / `ao`**: Physical channels, such as `"Dev1/ai0"` for the plant output and `"Dev1/ao0"` for the excitation and control action.
- **`terminal`**: Analog-input terminal configuration: `"Diff"`, `"RSE"` or `"NRSE"`. The input must accept it.
- **`Ts` / `sp`**: Sample period in seconds and setpoint.
- **`beta`**: Discrete-time controller basis.
- **`numM` / `denM`**: Discrete-time reference model.
- **`l`**: NCbT instrument length.
- **`simulate`, `pn` / `pd`**: Set `simulate=True` to replace the device with the plant `pn/pd`.
- **`path` / `save`**: Output directory and data-saving option.

##### PRBS and control parameters

The example uses a 20-second PRBS experiment from `0 V` to `4 V`, followed by a 30-second control experiment. The analog-output control action is constrained between `0 V` and `4 V`.

##### `exec()`

Opens the Data-Driven Control execution window. **Start complete cycle** collects the PRBS data, estimates ρ and runs the closed loop.

<span id="summary-of-execution"></span>

## Expected results

Inspect the excitation data, tuned coefficients and tracking response. Confirm the controller basis, reference model, and simulation or device configuration before relying on the result.

## Recording times
> With [hardware input timing](data_acquisition_nidaq.md#feedback-clocks), both phases use DAQmx scan times in place of host read completion. Check `strategy` separately for each phase. The host timing convention follows below.

Collection and control each have a separate clock in seconds. Offline simulation uses the configured discrete time step. See [NI timestamps](data_acquisition_nidaq.md#reading-ni-timestamps).

- `prbs.dat` contains the acquisition time, applied excitation in volts, and measured response.
- `measurement.dat` contains the closed-loop setpoint and measured response.
- `control_action.dat` contains the applied control voltage. Each row corresponds to the measurement used to calculate that action.
- `time.dat` contains the closed-loop measurement times in seconds. Its rows align with both closed-loop files. It is empty if control did not start.
- `timing.json` contains the timing source for each phase, the controller basis β and coefficients ρ, and timing diagnostics. In device runs, `diagnostics.collection_write_time` and `diagnostics.control_write_time` contain the write times. Offline simulation uses the same sample times for reads and writes.

To estimate from a saved PRBS run, select `prbs.dat` for **u** and leave **y** blank. PYDAQ reads the applied voltage, response, and time from that file. For closed-loop data, select `control_action.dat` for **u**, `measurement.dat` for **y** and **r**, and `time.dat` for **t**. Individual vector files from earlier runs remain supported.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
