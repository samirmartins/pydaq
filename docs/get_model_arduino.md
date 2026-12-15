---
title: System identification with Arduino
description: Use PRBS excitation and SysIdentPy to estimate and validate dynamic models
  from Arduino experimental data.
---

# Model Acquisition with Arduino

**Before you start:** [Configure Arduino](getting_started/arduino.md). Physical acquisition or output requires a connected device.

**NOTE 1**: before using PYDAQ with an Arduino board, make sure the board is recognized by your operating system as a USB/serial device. If the COM port does not appear in PYDAQ, install the required USB driver for your board, such as the Arduino IDE drivers or the CH340/CH341 driver for compatible boards, and reconnect the device.

**NOTE 2**: to acquire/send data with an Arduino board, the unified firmware provided here (located
at [arduino_code](https://github.com/samirmartins/pydaq/tree/main/pydaq/arduino_code)) must be uploaded to the Arduino first. This firmware handles communication via serial CSV. To maintain theoretical rigor in System Identification, the Get Model module operates strictly as a Single-Input Single-Output (SISO) system. Therefore, you must select exactly one analog input channel (e.g., A0) and one digital PWM output channel (e.g., D3).

**NOTE 3:** PYDAQ is programmed to use 10 bits as an ADC resolution, and 0 V and 5 V as the input range.
To change this, the user can alter the following variables:

```python
self.arduino_ai_bits = 10
self.ard_ai_max = 5
self.ard_ai_min = 0
```

## Obtaining the model using Graphical User Interface (GUI)

Using GUI to estimate the model is really straighforward and
require only two lines of code:

```python
from pydaq.pydaq_global import PydaqGui

PydaqGui()
```
After this command, the following screen will show up. In "Get Model"
screen the user is able to define parameters and start the experiment to estimate the model.

![Get model arduino](img/get_model_arduino.jpg)

## Parameters

 - **Device**: This option allows you to choose the Arduino you are going to use.

 - **Sample Period (s)**: The user can change the sample period, i.e., time (in seconds) between samples.

 - **Start saving data (s)**: Choose when the data will start being recorded to obtain the model.

 - **Session duration (s)**: The user can choose the session duration.

 - **Plot and Save data**: The user can choose whether to plot and save the data.

 - **Path**: Choose where data will be saved.

### Input Signal
#### PRBS
A pseudorandom binary sequence (PRBS) is a deterministic signal that alternates between two values and exhibits characteristics similar to white noise. The PRBS signal is inherently periodic, with a maximum period length of 2ⁿ–1, where n represents the order of the PRBS.
For more information: [Nonlinear System Identification: Theory and Practice with SysIdentPy](https://sysidentpy.org/book/0%20-%20Preface/).

In the **Config signal** button, the user can customize the signal parameters.

### Advanced Settings
The library used for obtaining mathematical models is [SysIdentPy](https://sysidentpy.org). It is a Python module for System Identification using NARMAX models, built on top of NumPy and distributed under the 3-Clause BSD license. You can configure its parameters and customize the way the mathematical model is obtained. Read more about this in the [SysIdentPy documentation](https://sysidentpy.org/).

By pressing the **Get Model** button, the program will start and the model will be obtained.

## Run Get model from the command line
```python
# Importing PYDAQ
from pydaq.get_model import GetModel

# Defining parameters
com_port_arduino = 'COM7'
# Single-Input Single-Output (SISO) configuration
ao_channels = ['D3']
ai_channels = ['A0']
session_duration_in_s = 100
sample_period_in_s = 0.5
save_data = True
plot_data = "realtime" # Can be realtime, end or no

# system identification parameters
degree = 2
start_save_time_in_s = 0
out_lag = 2
inp_lag = 2
num_info_val = 6
estimator = 'least_squares'
ext_lsq = True
perc_value_for_validation = 15  # Percentage reserved for validation

# PRBS input parameters
prbs_bits = 6
prbs_seed = 100
var_tb = 1

# Class GetModel
g = GetModel(
    com= com_port_arduino,
    ai_channels=ai_channels,
    ao_channels=ao_channels,
    session_duration= session_duration_in_s,
    ts= sample_period_in_s,
    save= save_data,
    plot_mode= plot_data,
    degree= 2,
    start_save_time= start_save_time_in_s,
    out_lag= out_lag,
    inp_lag= inp_lag,
    num_info_values= num_info_val,
    estimator= estimator,
    ext_lsq= ext_lsq,
    perc_value= perc_value_for_validation,
    prbs_bits= prbs_bits,
    prbs_seed= prbs_seed,
    var_tb= var_tb
    )

# Method get_model_arduino
g.get_model_arduino()

```
**NOTE**: data will be saved on desktop, by default. To change the path the user can define "g.path = Desired path".

If the user chooses to plot, this screen will appear:

![Get model signal](img/get_model_signal.jpg)

At the end of the user-defined time, screens with the results will be shown as depicted below.

## Example GIF

<figure class="demo-media"><video controls preload="none" poster="/img/get_model_signal.jpg" aria-label="System identification with Arduino — recorded demonstration"><source src="/img/getmodel_arduino_gif.mp4" type="video/mp4">Your browser does not support video.</video><figcaption>System identification with Arduino — recorded demonstration. <a href="/img/getmodel_arduino_gif.gif">Legacy animated preview</a> · <a href="/img/getmodel_arduino_gif.mp4">Download video</a></figcaption></figure>

## Expected results

The experiment collects input/output data and reports a candidate model and validation metrics. Inspect the predicted response and validation residuals before drawing conclusions.

## Next steps

- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
