# Data-Driven Control with Arduino

**NOTE 1**: Before using PYDAQ with an Arduino board, make sure that the board is recognized by the operating system as a USB/serial device. If the COM port does not appear in PYDAQ, install the required USB driver for the board, such as the Arduino IDE drivers or the CH340/CH341 driver for compatible boards, and reconnect the device.

**NOTE 2**: To acquire or send data using an Arduino board, the unified firmware available in https://github.com/samirmartins/pydaq/tree/main/pydaq/arduino_code must first be uploaded to the Arduino. This firmware handles communication through the PYDAQ serial CSV protocol.

The Data-Driven Control module operates strictly as a Single-Input Single-Output (SISO) system. Therefore, exactly one analog input channel, such as `A0`, and one digital PWM output channel, such as `D0`, must be selected.

**NOTE 3**: PYDAQ is configured to use a 10-bit ADC resolution and an input range from 0 V to 5 V. To change these settings, the user can modify the following variables:

```python
self.arduino_ai_bits = 10
self.ard_ai_max = 5
self.ard_ai_min = 0
```

## Controlling using the Graphical User Interface (GUI)

Using the GUI to perform Data-Driven Control using the method Non-iterative Correlation-based Tuning (NCbT) is straightforward and requires only two lines of code:

```python
from pydaq.pydaq_global import PydaqGui

PydaqGui()
```

After running the code, the GUI will appear. Navigate to the "Data-Driven Control" screen, where the experiment and control-session parameters can be configured.

## Parameters

- **Simulate**: When this option is enabled, the user can enter a mathematical model of the plant and simulate the complete experiment, from data collection to real-time control.

- **Device**: Select the Arduino board connected to the computer.

- **Setpoint**: Define the desired reference value for the controlled system.

- **Unit** *(optional)*: Define the unit of measurement used for the setpoint and measured output, such as °C, rpm, volts, or amperes.

- **β**: Define the controller structure using a matrix of discrete-time basis functions. Each \(\beta_i\) represents one basis function of the controller:

\[
\beta_i(q^{-1}) =
\frac{
b_{i,0} + b_{i,1}q^{-1} + \cdots + b_{i,n_b}q^{-n_b}
}{
a_{i,0} + a_{i,1}q^{-1} + \cdots + a_{i,n_a}q^{-n_a}
}.
\]

- **Reference Model**: Define the desired discrete-time closed-loop behavior of the system using numerator and denominator coefficient matrices.

- **NCbT Data Files**: If data from a previous experiment are already available and the objective is only to estimate the controller parameters, load the corresponding data files. The estimated result will appear in the **rho** field directly below the file-selection area.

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

### NCbT

The "NCbT" tab allows the user to review the controller-estimation parameters configured in the initial Data-Driven Control screen.

This tab displays the controller basis, reference model, instrument length, and other NCbT settings. The user can also configure the minimum and maximum control limits to ensure that the signal applied to the Arduino and the connected plant remains within a safe operating range.

After the PRBS collection is complete, PYDAQ uses the collected open-loop input and output data to estimate the controller parameters. The resulting \(\rho\) vector is displayed in this tab.

### Real-Time Control

After the controller parameters have been estimated, PYDAQ automatically constructs the controller and starts the closed-loop control phase.

The setpoint can be changed while the experiment is running. The graph in the upper-right area compares the controlled-system output with the selected setpoint. The graph in the lower-right area displays the control action applied.

## Example GIF

![](img/data_driven_control_arduino_gif.gif)