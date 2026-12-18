---
title: PID Control with Arduino
description: Configure P, PI, PD and PID control in simulation or with an Arduino
  single-input single-output experiment.
---

# PID Control with Arduino

**Before you start:** [Configure Arduino](getting_started/arduino.md). For physical operation, use compatible hardware; for supported offline control, see the simulation guide.

**NOTE 1**: before using PYDAQ with an Arduino board, make sure the board is recognized by your operating system as a USB/serial device. If the COM port does not appear in PYDAQ, install the required USB driver for your board, such as the Arduino IDE drivers or the CH340/CH341 driver for compatible boards, and reconnect the device.

**NOTE 2**: to acquire/send data with an Arduino board, the unified firmware provided here (located
at [arduino_code](https://github.com/samirmartins/pydaq/tree/main/pydaq/arduino_code)) must be uploaded to the Arduino first. This firmware handles communication via serial. To maintain theoretical rigor in classical control theory, the PID Control module operates strictly as a Single-Input Single-Output (SISO) system. Therefore, you must select exactly one analog input channel (e.g., A0) and one digital PWM output channel (e.g., D3).

**NOTE 3**: PYDAQ is programmed to use 10 bits as ADC resolution and 0 V to 5 V as the input range.
To change this, the user can alter the following variables:

```python
self.arduino_ai_bits = 10
self.ard_ai_max = 5
self.ard_ai_min = 0
```

## Controlling using Graphical User Interface (GUI)

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```

Select **PID Control** in the left rail, choose **Arduino** in the device family list at the top and select the serial port.

![PID Control Arduino — interface preview](img/pid_control_arduino_gui.png)

## Parameters

- **Operating mode**: hardware or **Simulation**, plus the input and output channels.
- **Reference and timing**: sample period, setpoint, unit and an optional equation applied to the measurement.
- **Controller gains**: controller type (P, PI, PD or PID) and the gains. **Preview PID equation** shows the resulting controller.
- **Recording**: save option and folder.

The footer button reads **Start hardware** or **Start simulation**.

## Simulated System

With **Simulation** selected, no device is required. Enter the plant transfer function and PYDAQ simulates the closed loop with the same controller.

## Real-Time Control

The control window plots the measurement, the error and the control action u(t). On hardware, a line under the plots says when u(t) sits at the 0 V or 5 V limit and the share of samples spent saturated. Edit the gains, setpoint or disturbance and select **Apply changes**. The integral action carries over: a new Ki rescales the accumulated integral so the control effort does not jump, and it only restarts when the integral term is switched on or off. **Stop** pauses the loop and **Save and close** ends the session.

A disturbance input can also be simulated during real-time control. It acts as a negative signal added after the control signal, as illustrated in the figure below.

<span id="example-gif"></span>

## Interface walkthrough

<figure class="demo-media"><video controls preload="none" poster="/img/pid_control_arduino_gui.png" aria-label="PID Control with Arduino — illustrative walkthrough"><source src="/img/pidcontrol_arduino_gif.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>PID Control with Arduino — illustrative walkthrough. <a href="/img/pidcontrol_arduino_gif.mp4">Download video</a></figcaption></figure>

## PID Control with Arduino (GUI via code)

It is possible to access the PID Control GUI directly with a few lines of code. This allows you to hardcode your hardware and controller settings for faster testing and deployment, bypassing the initial setup screens.

## Example

The following code demonstrates how to connect to an Arduino board, set the analog/digital channels, and launch the control interface with predefined PID parameters.

```python
import sys
from PySide6.QtWidgets import QApplication
from pydaq.guis.pid_control_window_dialog import PID_Control_Window_Dialog

app = QApplication(sys.argv)
plot_window = PID_Control_Window_Dialog()

# 1. Hardware Configuration
plot_window.check_board(
    board="arduino",
    hardware_id="COM7",
    ao=['D3'], # Single-Input Single-Output (SISO) configuration
    ai=['A0'],
    terminal=None,
    simulate=False
)

# 2. Controller & Logging Parameters
plot_window.set_parameters(
    kp=1.0, ki=0.2, kd=0.05, index=3,
    numerator=None, denominator=None,
    setpoint=2.0, unit="Voltage (V)",
    equationvu="", equationuv="",
    period=0.1, path=None, save=True
)

# 3. Launch the Application
plot_window.exec()
```

### Understanding the Methods

#### `check_board()`
This method injects the hardware configuration into the PyDAQ window.
* **`board`**: Type of board (`'arduino'` or `'nidaq'`).
* **`hardware_id`**: The communication port (e.g., `'COM7'` on Windows, `'/dev/ttyUSB0'` on Linux).
* **`ai` / `ao`**: Lists containing exactly one element defining the Analog Input (Sensor) and Digital/PWM Output (Actuator). Example: `ai=['A0']` and `ao=['D3']`.
* **`simulate`**: Set to `True` to run a mathematical simulation without hardware.

#### `set_parameters()`
This method sets the initial tuning for your controller and defines how data is saved. Pass `None` or `""` to fields you don't need to override.
* **`kp`, `ki`, `kd`**: Proportional, Integral, and Derivative gains.
* **`index`**: Controller Type (`0` = P, `1` = PI, `2` = PD, `3` = PID).
* **`setpoint`**: The target value the controller will try to reach.
* **`period`**: Sample period in seconds (e.g., `0.1` equals a 10Hz sampling rate).
* **`unit`**: The Y-axis label for the plot.
* **`path` / `save`**: Destination folder for `.dat` files. If `path` is `None`, it defaults to the user's Desktop. Set `save=True` to automatically save data when the window is closed.

#### `exec()`
Opens the control interface and starts the Qt event loop. This blocks the script until the window is closed by the user.

### Summary of Execution
* **`check_board`**: Selects Arduino as the control device and configures channels.
* **`set_parameters`**: Sets gains, setpoint, sampling period, and save path.
* **`exec()`**: Opens the control interface.

## Expected results

Observe the reference, measured output, tracking error and control action. Verify stability and saturation in simulation before operating a physical system.

Pauses remain visible in `time.dat`. With [S1](arduino_firmware.md#scheduled-output-and-feedback), `control_time.dat` contains confirmed pin update times including the final command. A missing frame stops the periodic loop. Older PYDAQ3 firmware polls from Python and can reuse the previous reading. Its final write has no following scan to confirm it.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
