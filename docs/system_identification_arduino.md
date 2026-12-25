---
title: System Identification with Arduino
description: Estimate and validate dynamic models from Arduino input and output measurements using SysIdentPy.
---

# System Identification with Arduino { #model-acquisition-with-arduino }

**Before you start:** [Configure Arduino and upload the firmware](getting_started/arduino.md). Physical acquisition or output requires a connected device.

**Note:** System Identification is SISO: select exactly one analog input (e.g. `A0`) and one PWM output (e.g. `D3`).

**Note:** PYDAQ is programmed to use 10 bits as an ADC resolution, and 0 V and 5 V as the input range.

## System Identification using Graphical User Interface (GUI) { #obtaining-the-model-using-graphical-user-interface-gui }

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```
Select **System Identification** in the left rail, choose **Arduino** in the device family list at the top and select the serial port.

![System Identification Arduino — interface preview](img/get_model_arduino.jpg)

## Parameters

See [Excitation signals](excitation_signals.md) for signal selection, parameter previews and recording formats.

- **Signal routing**: input and board-filtered PWM output channels, the **Excitation** signal (with **Auto-design PRBS** enabled by default), **Configure signal**, and **Model settings**.
- **Sampling**: sample period, session duration (disabled in **Live identification** mode), and **Start identification at (s)**. Earlier samples are excluded from identification but remain in the recording when saving is enabled.
- **ADC profile · PYDAQ4**: **Maximum precision** is the default. **Maximum performance** uses a faster ADC clock and may reduce effective resolution. The active profile is recorded in `timing.json`. Check the [benchmark](performance_benchmark.md) for this profile and the [PWM pin limits](arduino_firmware.md#sampling-limits).
- **Output**: plot option, save option, and folder. Every session saves `time.dat`, `input.dat`, `output.dat`, `timing.json`, and the model inside a timestamped `system_identification_YYYY-MM-DD_HH-MM-SS/` folder.

### Input Signal
#### PRBS
A pseudorandom binary sequence (PRBS) is a deterministic signal that alternates between two values and exhibits characteristics similar to white noise. The PRBS signal is inherently periodic, with a maximum period length of 2ⁿ–1, where n represents the order of the PRBS.
For more information: [Nonlinear System Identification: Theory and Practice with SysIdentPy](https://sysidentpy.org/book/0%20-%20Preface/).

**Configure signal** sets the PRBS bits, seed and `Tb_var`. Its side panel plots the sequence over the session and says how many periods of it the session holds.

See [Automatic PRBS design](automatic_prbs.md) for step-based configuration.

The start button stays disabled while the samples available for training or for validation would not exceed the largest lag of the model; the status line says how many each would have.

### Model Settings { #advanced-settings }
**Model settings** opens the model editor. Choose linear ARX or nonlinear NARX, set the lags, and review **Validation (%)**. In the editor, expand **Advanced settings** for term selection, the basis, automatic offline model selection, and estimator settings. See [Model settings and comparison](identification_models.md).

Select **System Identification** in the footer to collect data and estimate the model.

## Live identification

Set **Mode** to **Live identification** (which disables **Session duration**). Start with FROLS or AOLS in **Model settings** and configure the excitation as usual. The signal runs continuously and starts fitting as soon as at least 10 samples are available, using the exact requested validation share. **From the start** uses all usable samples, while **Last X samples** lets you change the window size during the same run. You can also change the validation share, fit interval, and model settings while collecting.

The synced output/input panels show the measured signal, free-run prediction, live equation, and RRSE trend. Samples that arrived since the last fit appear under **Awaiting fit**. Use **Stop and keep model** to end acquisition and open the selected model's equation, validation results, and export controls.

## Automatic offline model selection

Set **Mode** to **Fixed duration** and enable **Automatic model selection** before starting if you want an independent test on this recording. The search editor starts at 60% training, 20% validation and 20% test. For example, select FROLS and AOLS with input and output lags from 1 to 3, and degree 1 for a linear polynomial model. Review the candidate budget and actual partition sizes. The ranking uses the validation RRSE. After choosing the winner, PYDAQ scores it on the test interval and shows that score separately.

**Automatic selection…** also appears in the results of an ordinary or live experiment. The search marks such data as exploratory. If the planned PRBS recording is too short for three complete periods, start a new fixed-duration experiment with the offline option selected. See [Model settings and comparison](identification_models.md) for the search budget, metric and tie rule.

To balance dynamic prediction and static operating points, enable **Multiobjective identification** (which defaults to an automatic static sweep) and review the reference curve and method in **Pareto settings…**. The Pareto dialog separates validation selection (**01 Pareto front (validation)** and **02 Model fit (validation)**) from on-demand independent testing (**03 Model test** → **Evaluate on test set**), selecting the active model directly from the table or scatter plot. See the [multiobjective workflow](identification_models.md#multiobjective-identification).

## Run System Identification from the command line { #run-get-model-from-the-command-line }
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
identification_start_s = 0
out_lag = 2
inp_lag = 2
num_info_val = 6
estimator = 'LeastSquares'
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
    degree= degree,
    start_save_time= identification_start_s,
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

# Optional ADC configuration (default values)
g.arduino_ai_bits = 10
g.ard_ai_max = 5
g.ard_ai_min = 0

# Method get_model_arduino
g.get_model_arduino()

```
**Note:** Data is saved to the Desktop by default. To change the output directory, set `g.path = "path/to/directory"`.

If the user chooses to plot, this screen will appear:

![System Identification signal](img/get_model_signal_arduino.jpg)

At the end of the session, PYDAQ shows the validation results and the model equation.

<span id="example-gif"></span>

## Interface walkthrough

![Offline PRBS System Identification with Arduino — live desktop recording](img/demos/sysid_offline_prbs.gif)

![Automatic PRBS design with Arduino — live desktop recording](img/demos/sysid_auto_prbs.gif)

![Live Identification with Arduino — live desktop recording](img/demos/sysid_live.gif)

![Multiobjective Identification Pareto front and Model test with Arduino — live desktop recording](img/demos/sysid_multiobjective.gif)

## Expected results

The experiment collects input/output data and reports a candidate model and validation metrics. Inspect the predicted response and validation residuals before drawing conclusions.

**On the PYDAQ test bench** (Arduino Mega, `D3` → 2 kΩ → `A0` with 22 µF to ground, nominal τ = 44 ms): the validation RRSE was 0.0107, with a static gain of 0.99 and a dominant pole equivalent to τ = 44.8 ms.

The results window summarizes the free-run validation and preserves the residual plots, model equation and regressor table. Choose **Compare models…** to fit a second model to the same recording.

For a linear ARX model, use **H(z)** and **H(s)** next to **ARX equation**. The transfer functions describe changes in output due to changes in input. Any constant stays in the model equation. **H(s)** is the equivalent under the inverse bilinear (Tustin) transform, using the board timer period. The tab shows the period and its source. If the period cannot be established, only **H(z)** is available.

**Copy LaTeX** includes the available transfer functions. **Export report…** also records the sampling period used for the conversion and saves both tables as Markdown.

Select **Save model…** to export the fitted model as a SysIdentPy `.syspy` file. To reuse it in Python:

```python
from sysidentpy.utils.save_load import load_model

model = load_model(file_name="model.syspy")
```

Provide the input data and initial output samples when calling `model.predict()`. Only load trusted `.syspy` files because SysIdentPy uses Python's pickle format.

The fit uses confirmed command and output pairs. The start threshold applies to the measured output times. A gap or late command leaves the recording available for inspection and skips the fit.

## Next steps

- [Try ARX selection and Pareto analysis offline](jupyter_notebooks.md#offline-system-identification-examples)
- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
