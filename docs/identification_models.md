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
| Term selection | FROLS | Evaluates model sizes up to the selected term limit and uses AIC, AICc, BIC, FPE, LILC or APRESS. APRESS exposes lambda. PYDAQ checks how many samples remain after the lags before evaluating terms. |
| Term selection | AOLS | Uses a term limit, terms per iteration and a residual stopping threshold. AOLS estimates coefficients without extended least squares and does not supply an ERR for each term. |
| Term selection | ER, MERR, MetaMSS, OIF, OOS, OSF, RMSS and UOFR | The editor shows settings for each method. O2S is a second name for OOS in SysIdentPy 0.9.2. MetaMSS uses Polynomial and an internal split of the training data. |
| Basis | Polynomial | Uses lagged inputs and outputs and their products up to the selected degree. |
| Basis | Fourier | Uses sine and cosine terms. Choose the number of harmonics and the basis period, and optionally include polynomial terms. The period is the scale of the basis argument. Set the sampling period and the excitation frequencies in the experiment settings. |
| Basis | Bernstein, Bilinear, Hermite, HermiteNormalized, Laguerre and Legendre | Use the available intercept and ensemble controls. Bernstein scales each channel with bounds learned from training, clips the normalized argument to [0, 1], and saves those bounds in the model. Bilinear uses FROLS and degree 2 or above. |
| Coefficient estimator | Least squares, Ridge and other SysIdentPy estimators | The editor shows settings supported by the installed class, such as Ridge regularization or the RLS forgetting factor. |

**Extended least squares (unbiased)** fits an additional residual model for supported FROLS configurations. The editor explains when it is unavailable and shows the iteration count when enabled. Available settings depend on the installed dependencies. Fourier is offered on versions of SysIdentPy with the feature mapping required to label the actual selected harmonics. The estimator menu marks NonNegativeLeastSquares unavailable with SciPy 1.18 and SysIdentPy 0.9.2 because that SysIdentPy version still passes the removed `atol` argument to SciPy's `nnls`.

MERR uses SysIdentPy 0.9.2 and a measured static input/output curve. Choose **Polynomial**, set the static weight and provide a two-column file in sample order. Use whitespace-separated values for `.dat` or `.txt` and comma-separated values for `.csv`. The number of rows must match the dynamic training segment. In offline search, use the training count shown before starting. PYDAQ uses the static curve and the dynamic training data to select terms. The dynamic training data determines the coefficients. The validation and test intervals come from the dynamic experiment.

## Read and compare results

**Validation** shows the measured output and the free-run prediction for the held-out data. The summary reports the selected method, sample counts and root relative squared error (RRSE). Inspect the residual autocorrelation and input–residual cross-correlation, the equation, coefficients and individual ERR values where available. Linear polynomial ARX results also show the applicable discrete and inverse Tustin transfer functions.

To try a different configuration, choose **Fit and compare another model…** in the results window. For example, fit with FROLS and AIC, then change the candidate criterion to BIC. The comparison uses the same applied input and measured output from the original experiment, with the same training and validation boundaries. Both free runs start forecasting at the same instant, after the largest lag of the two models. The comparison reports the error on that common interval. The original result remains available, and **Save candidate model…** saves the second fitted model in SysIdentPy format.

## Read metrics from live and offline identification

In live mode, PYDAQ fits one model at a time. If the model configuration changes while fitting, the latest settings take precedence. The default interval is two seconds. The interval increases when a fit takes longer, so recording can continue in the background. FROLS and AOLS are available live. Use a fixed-duration experiment to try the other methods.

In offline search, the three data segments are chronological. A candidate sees only the training data during fitting. Each validation prediction starts with measured lag history and then runs freely over the same scored interval. RRSE divides the prediction error norm by the error norm of a constant prediction equal to the mean of the scored output. Values below 1 improve on that descriptive reference. Among validation errors within 0.000001 of the best error in a group, the model with fewer terms ranks first. A remaining tie follows candidate order.

The search defaults to 24 candidates, supports up to 64, and starts no new fits after 90 seconds. The progress display reports models that were evaluated, rejected or skipped. Cancel stops the search after the current fit. Export the selected `.syspy` model or a JSON search report with the ranked settings, interval boundaries, validation RRSE, test RRSE and dependency versions. Plan a new recording with automatic selection enabled to keep the test independent when you have already inspected the available data.

## Python configuration

The existing `GetModel` options still apply. Use the keyword-only options to select a method, criterion, basis or estimator settings:

```python
from pydaq.get_model import GetModel

model = GetModel(degree=1, information_criterion="bic",
                 estimator="RidgeRegression", estimator_options={"alpha": 0.01},
                 ext_lsq=False)
```

For AOLS use `selection_method="aols"` and `ext_lsq=False`. Configure its stopping and selection settings with `aols_terms`, `aols_group_size` and `aols_threshold`. Select the Fourier basis with `basis="fourier"` and set `fourier_harmonics`, `fourier_period` and `fourier_ensemble`.
