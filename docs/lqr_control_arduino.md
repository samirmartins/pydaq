---
title: LQR Control with Arduino
description: Configure discrete state-space matrices and tuning weights to study LQR
  control with supported Arduino channels.
---

# LQR Control with Arduino boards

**Before you start:** [Configure Arduino](getting_started/arduino.md). For physical operation, use compatible hardware; for supported offline control, see the simulation guide.

**NOTE 1**: before using PYDAQ with an Arduino board, make sure the board is recognized by your operating system as a USB/serial device. If the COM port does not appear in PYDAQ, install the required USB driver for your board, such as the Arduino IDE drivers or the CH340/CH341 driver for compatible boards, and reconnect the device.

**NOTE 2**: to acquire/send data with an Arduino board, the unified firmware provided here (located at [arduino_code](https://github.com/samirmartins/pydaq/tree/main/pydaq/arduino_code)) must be uploaded to the Arduino first.

**NOTE 3**: LQR (Linear Quadratic Regulator) control requires defining the state-space matrices (A, B, C, D) of your system, as well as the weight matrices (Q and R) to calculate the optimal gain matrix K. Since digital output ports are used, the control effort output will be bounded between 0 V and 5 V.

**NOTE 4**: the matrices provided to the PYDAQ interface or script MUST be in their **discrete-time** form (A_d, B_d, C_d, D_d). The library assumes that the user has already discretized the continuous system model using a method of their choice (e.g., Euler or Zero-Order Hold) according to the defined sample period (`ts`).

**NOTE 5**: the PYDAQ LQR interface allows users to define state references (x_{ref}) and equilibrium inputs (u_{eq}) for setpoint tracking through a dedicated widget. Within the control loop, these parameters are actively processed to calculate the state error and compute the optimal control law at each sampling period.

Specifically, the regulator implements the following mathematical formulations:

1. **State Error Vector Calculation (e):**
   Defines the deviation of the current measured state vector (x) from the desired reference trajectory or setpoint (x_{ref\_vec}):
   e = x - x_{ref\_vec}

2. **Optimal Control Effort (u):**
   Computes the multi-input control action applied to the system, combining the optimal state-feedback gains (K) with the feedforward equilibrium input vector (u_{eq\_vec}) to achieve zero steady-state error:
   u = -K \cdot e + u_{eq\_vec}

*Note: The generated control effort u is automatically clipped/saturated between 0 V and 5 V before being converted to 8-bit Duty Cycle values (0-255) and transmitted to the Arduino digital pins.*

## LQR Control using Graphical User Interface (GUI)

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **LQR Control** in the left rail, choose **Arduino** in the device family list at the top and select the serial port.

![LQR Control Arduino — interface preview](img/lqr_control_arduino_gui.png)

- **Operating mode**: hardware or **Simulation**, plus the input channels and PWM output pins.
- **System and reference**: sample period, session duration, **Edit matrices** (A, B, C, D, Q and R) and the reference (x_ref and u_eq). The editor keeps **Apply matrices** disabled while Q is not symmetric positive semidefinite, R is not positive definite, or no LQR gain exists for (A, B). While the matrices are valid, its side panel shows the gain K the session will use and the closed-loop poles of A − BK with their magnitudes, so you can check stability before applying. With the reference on, **Edit reference…** reopens its values. On hardware, select as many analog inputs as states and as many outputs as inputs of the matrices; until then the start button stays disabled.
- **Plot and recording**: plots and the folder for saved data.

The footer button reads **Start hardware** or **Start simulation**.

## LQR Control using command line

It will be presented how to use LQRControl (and lqr_control_arduino) to perform an optimal closed-loop control experiment using an Arduino board.

First, import the library and define the parameters:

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

Then, instantiate a class with defined parameters and start the control loop:

```python
# Instantiate the LQRControl class
l = LQRControl(
    com="COM7",
    ts=0.1,
    session_duration=10.0,
    plot_mode="realtime",  # Options: "realtime", "end", or "no"
    save=True
)

# Set multi-channel configuration explicitly
l.channels = ['A0', 'A1']    # AI channels (Must match the number of states)
l.ao_channels = ['D3']       # AO channel (Must match the number of inputs)

# Assign matrices
l.A, l.B, l.Q, l.R = map(np.asarray, (A_matrix, B_matrix, Q_matrix, R_matrix))

# Execute control loop
l.lqr_control_arduino()
```

If you choose to plot, you can see the system states and the control effort sent on screen, as shown below:

<figure class="demo-media"><video controls preload="none" poster="/img/lqr_control_arduino_gui.png" aria-label="LQR Control with Arduino — illustrative walkthrough"><source src="/img/lqrcontrol_arduino.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>LQR Control with Arduino — illustrative walkthrough. <a href="/img/lqrcontrol_arduino.mp4">Download video</a></figcaption></figure>

## Expected results

Inspect the state trajectories and control effort. Validate dimensions, discrete-time matrices, weighting matrices, and any actuator bounds before using hardware.

The cycle time in `time.dat` is the first ADC reading of the scan. For multiple states, `states_time.dat` follows the columns of `states.dat`. The plots group outputs by measurement cycle. [S1](arduino_firmware.md#scheduled-output-and-feedback) records completion of each group of pin writes separately in `control_time.dat`.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
