---
title: Model settings and comparison
description: Choose a model, review held-out validation and compare two fits from one experiment.
---

# Model settings and comparison

Open **System Identification**, select the device and channels, then set the excitation and sampling. The experiment summary shows the planned training and validation sample counts. Actual counts depend on the aligned samples obtained during the run. For PRBS designed automatically, the split uses complete periods. Multisine, chirp and double pulse also use complete blocks when fitting and validating.

## Configure the model

Open the model settings from **Advanced settings** on the experiment page. Choose **Linear (ARX)** for a first-degree polynomial or **Nonlinear (NARX)** for a nonlinear model. Set the input and output lag limits and the share of data reserved for validation. The standard configuration uses **FROLS**, **AIC**, the **Polynomial** basis and **LeastSquares**.

Expand **Advanced model settings** to see the choices for term selection and coefficient estimation.

| Setting | Options | What it controls |
| --- | --- | --- |
| Term selection | FROLS | Evaluates model sizes up to the selected term limit and uses AIC, AICc or BIC. AICc requires enough usable training samples for the largest candidate. |
| Term selection | AOLS | Uses a term limit, terms per iteration and a residual stopping threshold. AOLS estimates coefficients without extended least squares and does not supply an ERR for each term. |
| Basis | Polynomial | Uses lagged inputs and outputs and their products up to the selected degree. |
| Basis | Fourier | Uses sine and cosine terms. Choose the number of harmonics and the basis period, and optionally include polynomial terms. The period is the scale of the basis argument. Set the sampling period and the excitation frequencies in the experiment settings. |
| Coefficient estimator | Least squares, Ridge and other SysIdentPy estimators | The editor shows settings supported by the installed class, such as Ridge regularization or the RLS forgetting factor. |

**Extended least squares (unbiased)** fits an additional residual model for supported FROLS configurations. The editor explains when it is unavailable and shows the iteration count when enabled. Available settings depend on the installed dependencies. Fourier is offered on versions of SysIdentPy with the feature mapping required to label the actual selected harmonics. The estimator menu marks NonNegativeLeastSquares unavailable if the installed SysIdentPy calls SciPy's `nnls` with the removed `atol` argument.

## Read and compare results

**Validation** shows the measured output and the free-run prediction for the held-out data. The summary reports the selected method, sample counts and root relative squared error (RRSE). Inspect the residual autocorrelation and input–residual cross-correlation, the equation, coefficients and individual ERR values where available. Linear polynomial ARX results also show the applicable discrete and inverse Tustin transfer functions.

To try a different configuration, choose **Fit and compare another model…** in the results window. For example, fit with FROLS and AIC, then change the candidate criterion to BIC. The comparison uses the same applied input and measured output from the original experiment, with the same training and validation boundaries. Both free runs start forecasting at the same instant, after the largest lag of the two models. The comparison reports the error on that common interval. The original result remains available, and **Save candidate model…** saves the second fitted model in SysIdentPy format.

## Python configuration

The existing `GetModel` options still apply. Use the keyword-only options to select a method, criterion, basis or estimator settings:

```python
from pydaq.get_model import GetModel

model = GetModel(degree=1, information_criterion="bic",
                 estimator="RidgeRegression", estimator_options={"alpha": 0.01},
                 ext_lsq=False)
```

For AOLS use `selection_method="aols"` and `ext_lsq=False`. Configure its stopping and selection settings with `aols_terms`, `aols_group_size` and `aols_threshold`. Select the Fourier basis with `basis="fourier"` and set `fourier_harmonics`, `fourier_period` and `fourier_ensemble`.
