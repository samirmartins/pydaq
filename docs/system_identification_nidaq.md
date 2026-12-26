---
title: System Identification with NI-DAQ
description: Estimate black-box dynamic models from NI-DAQ input-output measurements
  using the SysIdentPy integration.
---

# System Identification with NI-DAQ Boards { #model-acquisition-with-ni-daq-boards }

**Before you start:** [Install NI-DAQmx and configure the device](getting_started/nidaq.md). Physical acquisition or output requires a connected device.

## System Identification using Graphical User Interface (GUI) { #obtaining-the-model-using-graphical-user-interface-gui }

Run `pydaq` in your terminal or open the interface from Python:

```python
import pydaq

pydaq.gui()
```
Select **System Identification** in the left rail, choose **NI-DAQ** in the device family list at the top and select the device.

![System Identification NI-DAQ - interface preview](img/system_identification_nidaq.jpg)

## Parameters

See [Excitation signals](excitation_signals.md) for signal selection, parameter previews and recording formats.

- **Signal routing**: input and output channels, terminal configuration, the **Excitation** signal (with **Auto-design PRBS** enabled by default), **Configure signal**, and **Model settings**.
- **Sampling**: sample period, session duration (disabled in **Live identification** mode), and **Start identification at (s)**. Earlier samples are excluded from identification but remain in the recording when saving is enabled.
- **Output**: plot option, save option, and folder. Recordings go into a timestamped `system_identification_YYYY-MM-DD_HH-MM-SS/` folder. Select **Save model…** to export the fitted model separately.

### Input Signal
#### PRBS
A pseudorandom binary sequence (PRBS) is a deterministic signal that alternates between two values and exhibits characteristics similar to white noise. The PRBS signal is inherently periodic, with a maximum period length of 2ⁿ–1, where n represents the order of the PRBS.
For more information: [Nonlinear System Identification: Theory and Practice with SysIdentPy](https://sysidentpy.org/book/0%20-%20Preface/)

**Configure signal** sets the PRBS bits, seed and `Tb_var`, and the low and high output levels of the sequence (0 V and 5 V by default, as `ao_min` and `ao_max` in code). Keep both levels within the range your plant accepts. Its side panel plots the sequence over the session and says how many periods of it the session holds.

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
from pydaq.system_identification import SystemIdentification

# Defining parameters
device_name = "Dev1"
# Single-Input Single-Output (SISO) configuration
ao_channels = ['ao0']
ai_channels = ['ai0']
terminal = "Diff"
ao_min = 0
ao_max = 5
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
estimator = "LeastSquares"
ext_lsq = True
perc_value_for_validation = 15  # Percentage reserved for validation

# PRBS input parameters
prbs_bits = 6
prbs_seed = 100
var_tb = 1

# Class SystemIdentification
g = SystemIdentification(
    device=device_name,
    ai_channels=ai_channels,
    ao_channels=ao_channels,
    ao_min=ao_min,
    ao_max=ao_max,
    terminal=terminal,
    session_duration= session_duration_in_s,
    ts= sample_period_in_s,
    save= save_data,
    plot_mode= plot_data,
    degree=degree,
    start_save_time=identification_start_s,
    out_lag=out_lag,
    inp_lag=inp_lag,
    num_info_values=num_info_val,
    estimator=estimator,
    ext_lsq=ext_lsq,
    perc_value=perc_value_for_validation,
    prbs_bits=prbs_bits,
    prbs_seed=prbs_seed,
    var_tb=var_tb,
)

# Method system_identification_nidaq
g.system_identification_nidaq()
```
**Note:** Data is saved to the Desktop by default. To change the output directory, set `g.path = "path/to/directory"`.

If the user chooses to plot, this screen will appear:

![System Identification signal](img/system_identification_signal.jpg)

At the end of the session, PYDAQ shows the validation results and the model equation.


![Offline PRBS System Identification live desktop recording](img/demos/sysid_offline_prbs.gif)

![Automatic PRBS design live desktop recording](img/demos/sysid_auto_prbs.gif)

![Live Identification desktop recording](img/demos/sysid_live.gif)

![Multiobjective Identification Pareto front and Model test live desktop recording](img/demos/sysid_multiobjective.gif)

*Recorded with an Arduino board; the NI-DAQ interface workflow is identical apart from device and channel selection.*

## Expected results

The experiment collects input/output data and reports a candidate model and validation metrics. Inspect the predicted response and validation residuals before drawing conclusions.

The results window summarizes the free-run validation and preserves the residual plots, model equation and regressor table. Choose **Compare models…** to fit a second model to the same recording.

For a linear ARX model, use **H(z)** and **H(s)** next to **ARX equation**. The transfer functions describe changes in output due to changes in input. Any constant stays in the model equation. **H(s)** is the equivalent under the inverse bilinear (Tustin) transform, using the DAQmx sample clock period or an estimate from host timestamps for software-timed runs. The tab shows the period and its source. If the period cannot be established, only **H(z)** is available.

**Copy LaTeX** includes the available transfer functions. **Export report…** also records the sampling period used for the conversion and saves both tables as Markdown.

Select **Save model…** to export the fitted model as a SysIdentPy `.syspy` file. To reuse it in Python:

```python
from sysidentpy.utils.save_load import load_model

model = load_model(file_name="model.syspy")
```

Provide the input data and initial output samples when calling `model.predict()`. Only load trusted `.syspy` files because SysIdentPy uses Python's pickle format.

## Recording times

`time.dat` records the response. `input_time.dat` records the corresponding scheduled excitation edge or host write completion. If buffered output is unavailable, PYDAQ writes and reads on demand. It skips fitting after incomplete or unpaired recordings or a missed software deadline. See [NI timestamps](data_acquisition_nidaq.md#reading-ni-timestamps).

## Next steps

- [Output files and column order](experiment_output_files.md#system-identification)
- [Try ARX selection and Pareto analysis offline](jupyter_notebooks.md#offline-system-identification-examples)
- [Browse experiment examples](jupyter_notebooks.md)
- [Troubleshoot errors](error_dictionary.md)
- [View core API reference](reference/index.md)
