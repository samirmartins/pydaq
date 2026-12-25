---
title: LQR Control with NI-DAQ
description: Configure discrete state-space and cost matrices for simulated or hardware
  linear quadratic regulator experiments.
---

# LQR Control with NI-DAQ boards

**Before you start:** [Install NI-DAQmx and configure the device](getting_started/nidaq.md). For physical operation, use compatible hardware; for supported offline control, see the simulation guide.

**Note:** LQR (Linear Quadratic Regulator) control requires defining the state-space matrices (A, B, C, D) of your system, as well as the weight matrices (Q and R) to calculate the optimal gain matrix K. Analog output ranges should be configured according to your system hardware limits.

**Note:** The matrices provided to the PYDAQ interface or script MUST be in their **discrete-time** form (A_d, B_d, C_d, D_d). The library assumes that the user has already discretized the continuous system model using a method of their choice (e.g., Euler or Zero-Order Hold) according to the defined sample period (`ts`).

**Note:** the reference tab sets the state reference x_{ref} and the equilibrium input u_{eq}. Type a fixed reference in the table, or load a `.dat` or `.txt` file: one row is a fixed reference, several rows are a trajectory applied one row per sample. See [`examples/data/trajectory_test.txt`](https://github.com/samirmartins/pydaq/blob/main/examples/data/trajectory_test.txt) for the format.

Regardless of whether a fixed setpoint or a dynamic trajectory is selected, the regulator actively computes the following state-space control equations at each sampling period:

1. **State Error Vector Calculation (e):**
   Defines the deviation of the current measured state vector (x) acquired from the NI-DAQ analog input channels from the desired reference vector (x_{ref\_vec}):
   e = x - x_{ref\_vec}

2. **Optimal Control Effort (u):**
   Computes the multi-input optimal control action to be sent to the plant via the NI-DAQ analog output channels. It combines the optimal state-feedback gains (K) with the feedforward equilibrium input vector (u_{eq\_vec}) to track trajectories with zero steady-state error:
   u = -K \cdot e + u_{eq\_vec}

*Note: The calculated control effort u is automatically clipped/saturated between the minimum and maximum voltage constraints configured in the interface (typically 0 V to 5 V) before being written directly to the National Instruments analog output task.*

## LQR Control using Graphical User Interface (GUI)

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **LQR Control** in the left rail, choose **NI-DAQ** in the device family list at the top and select the device.

![LQR Control NI-DAQ — interface preview](img/lqr_control_nidaq_gui.png)

- **Operating mode**: hardware or **Simulation**, plus the input and output channels and terminal configuration.
- **System and reference**: sample period, session duration, **Edit matrices** (A, B, C, D, Q and R) and the reference (x_ref and u_eq). The editor keeps **Apply matrices** disabled while Q is not symmetric positive semidefinite, R is not positive definite, or no LQR gain exists for (A, B). While the matrices are valid, its side panel shows the gain K the session will use and the closed-loop poles of A − BK with their magnitudes, so you can check stability before applying. With the reference on, **Edit reference…** reopens its values. On hardware, select as many analog inputs as states and as many outputs as inputs of the matrices; until then the start button stays disabled.
- **Plot and recording**: plots and the folder for saved data.

The footer button reads **Start hardware** or **Start simulation**.

## LQR Control using command line

Use LQRControl (method `lqr_control_nidaq`) to perform an optimal closed-loop control experiment using an NI-DAQ board.

Firstly, import the library and define the parameters:

```python
# Importing PYDAQ
import numpy as np
from pydaq.lqr_control import LQRControl

# Defining LQR Matrices (Example for a 2-state, 1-input system)
A_matrix = [[1.0, 0.1], 
            [0.0, 1.0]]
B_matrix = [[0.005], 
            [0.1]]
Q_matrix = [[10.0, 0.0], 
            [0.0, 1.0]]
R_matrix = [[0.1]]
```

Then, instantiate a class with the defined parameters and start the control loop:

```python
# Instantiate the LQRControl class
l = LQRControl(
    device="Dev1",
    terminal="RSE",        # Terminal configuration: 'Diff', 'RSE', or 'NRSE'
    ts=0.1,
    session_duration=10.0,
    plot_mode="realtime",  # Options: "realtime", "end", or "no"
    save=True
)

# Set multi-channel configuration explicitly
l.channels = ['ai0', 'ai1']  # AI channels (Must match the number of states)
l.ao_channels = ['ao0']      # AO channel (Must match the number of inputs)

# Assign matrices
l.A, l.B, l.Q, l.R = map(np.asarray, (A_matrix, B_matrix, Q_matrix, R_matrix))

# Execute control loop
l.lqr_control_nidaq()
```

If you choose to plot, you can see the system states and the control effort sent on screen, as shown below:

<figure class="demo-media"><video controls preload="none" poster="/img/lqr_control_nidaq_gui.png" aria-label="LQR Control with NI-DAQ — illustrative walkthrough"><source src="/img/lqrcontrol_nidaq.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>LQR Control with NI-DAQ — illustrative walkthrough. <a href="/img/lqrcontrol_nidaq.mp4">Download video</a></figcaption></figure>

## Expected results

Inspect the state trajectories and control effort. Validate dimensions, discrete-time matrices, weighting matrices, and any actuator bounds before using hardware.

## Recording times

`time.dat` records the state scan. `states_time.dat` gives individual conversion times when available. `control_time.dat` records the output observation. The [feedback mode](data_acquisition_nidaq.md#feedback-clocks) determines the time source. See [NI timestamps](data_acquisition_nidaq.md#reading-ni-timestamps).

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
