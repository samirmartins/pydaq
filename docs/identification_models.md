---
title: Model settings and comparison
description: Choose a model, review held-out validation and compare two fits from one experiment.
---

# Model settings and comparison

Open **System Identification**, select the device and channels, then set the excitation and sampling. The experiment summary shows the planned training and validation sample counts. Actual counts depend on the aligned samples obtained during the run. The first measured samples used to initialize a forecast are excluded from its error metrics and residuals. For PRBS designed automatically, the split uses complete periods. Multisine, chirp and double pulse also use complete blocks when fitting and validating.

| Goal | Workflow |
| --- | --- |
| Watch the fit evolve during acquisition | [Live identification](#read-metrics-from-live-and-offline-identification) |
| Compare two settings on one recording | [Compare models](#read-and-compare-results) |
| Reserve an independent test interval | [Automatic model selection](#read-metrics-from-live-and-offline-identification) before acquisition |
| Balance transient and steady-state errors | [Multiobjective identification](#multiobjective-identification) |

Try the [ARX and Pareto notebooks](jupyter_notebooks.md#offline-system-identification-examples) without hardware.

## Configure the model

Open the model settings from **Model settings** on the experiment page. Choose **Linear (ARX)** for a first-degree polynomial or **Nonlinear (NARX)** for a nonlinear model. Set the input and output lag limits and the share of data reserved for validation. The standard configuration uses **FROLS**, **AIC**, the **Polynomial** basis and **LeastSquares**.

Expand **Advanced settings** to see the choices for term selection and coefficient estimation.

| Setting | Options | What it controls |
| --- | --- | --- |
| Term selection | FROLS | Evaluates model sizes up to the selected term limit and uses AIC, AICc, BIC, FPE, LILC or APRESS. APRESS exposes lambda. PYDAQ checks how many samples remain after the lags before evaluating terms. |
| Term selection | AOLS | Uses a term limit, terms per iteration and a residual stopping threshold. AOLS estimates coefficients without extended least squares and does not supply an ERR for each term. |
| Term selection | ER, MERR, MetaMSS, OIF, OOS, OSF, RMSS and UOFR | The editor shows settings for each method. O2S is a second name for OOS in SysIdentPy 0.9.2. MetaMSS uses Polynomial and an internal split of the training data. |
| Basis | Polynomial | Uses lagged inputs and outputs and their products up to the selected degree. |
| Basis | Fourier | Uses sine and cosine terms. Choose the number of harmonics and the basis period, and optionally include polynomial terms. The period is the scale of the basis argument. Set the sampling period and the excitation frequencies in the experiment settings. |
| Basis | Bernstein, Bilinear, Hermite, HermiteNormalized, Laguerre and Legendre | Use the available intercept and ensemble controls. Bernstein scales each channel with bounds learned from training, clips the normalized argument to [0, 1], and saves those bounds in the model. Bilinear uses FROLS and degree 2 or above. |
| Coefficient estimator | Least squares, Ridge and other SysIdentPy estimators | The editor shows settings supported by the installed class, such as Ridge regularization or the RLS forgetting factor. |

**Extended least squares** fits an additional residual model for supported FROLS configurations. The editor explains when it is unavailable and shows the iteration count when enabled. Available settings depend on the installed dependencies. Fourier is offered on versions of SysIdentPy with the feature mapping required to label the actual selected harmonics. The estimator menu marks NonNegativeLeastSquares unavailable with SciPy 1.18 and SysIdentPy 0.9.2 because that SysIdentPy version still passes the removed `atol` argument to SciPy's `nnls`.

**MERR as a term selector** uses SysIdentPy 0.9.2 and a measured static input/output curve. Choose **Polynomial**, set the static weight and provide a two-column file in sample order. Use whitespace-separated values for `.dat` or `.txt` and comma-separated values for `.csv`. The number of rows must match the dynamic training segment. In offline search, use the training count shown before starting. PYDAQ uses the static curve and the dynamic training data to select terms. The dynamic training data determines the coefficients. The validation and test intervals come from the dynamic experiment.

## Read and compare results

See [model exports](experiment_output_files.md#model-exports) for the available file formats.

**Validation** shows the measured output and the free-run prediction for the held-out data. The summary reports the selected method, sample counts and root relative squared error (RRSE). Inspect the residual autocorrelation and input–residual cross-correlation, the equation, coefficients and individual ERR values where available. Linear polynomial ARX results also show the applicable discrete and inverse Tustin transfer functions.

To try a different configuration, choose **Compare models…** in the results window. For example, fit with FROLS and AIC, then change the candidate criterion to BIC. The comparison uses the same applied input and measured output from the original experiment, with the same training and validation boundaries. Both free runs start forecasting at the same instant, after the largest lag of the two models. The comparison reports the error on that common interval. The original result remains available, and **Save candidate model…** saves the second fitted model in SysIdentPy format.

## Read metrics from live and offline identification

In live mode, PYDAQ fits one model at a time starting as soon as 10 samples are available and splits each window using the exact validation percentage. After a settings change, the display identifies the previous fit until a new one succeeds. The default interval is two seconds. The interval increases when a fit takes longer, so recording can continue in the background. FROLS and AOLS are available live. Use a fixed-duration experiment to try the other methods.

In offline search, the three data segments are chronological. A candidate sees only the training data during fitting. Each validation prediction starts with measured lag history and then runs freely over the same scored interval. RRSE divides the prediction error norm by the error norm of a constant prediction equal to the mean of the scored output. Values below 1 improve on that descriptive reference. Among validation errors within 0.000001 of the best error in a group, the model with fewer terms ranks first. A remaining tie follows candidate order.

**Max. candidates** defaults to 24 and accepts up to 64. The search distributes the budget across the selected methods. Clear FROLS to exclude it from the search. The search starts no new fits after 90 seconds. The progress display reports models that were evaluated, rejected or skipped. Cancel stops the search after the current fit. Export the selected `.syspy` model or a JSON search report with the ranked settings, interval boundaries, validation RRSE, test RRSE and dependency versions. Plan a new recording with automatic selection enabled to keep the test independent when you have already inspected the available data.

## Multiobjective identification

Enable **Multiobjective identification** (which defaults to an automatic static sweep) and open **Pareto settings…** in System Identification. Choose **MERR** to compare term structures or **AILS** to compare coefficient sets for a polynomial structure. Both use the same dynamic training and validation intervals for all candidates. After AILS refinement, the ERR values describe the original term selection. The front relates free-run dynamic RRSE (validation) to static output MAE (V), with a FROLS/AIC reference for comparison.

**MERR in Pareto analysis** accepts a static curve with a different number of points. PYDAQ sets aside the static validation points, then interpolates the remaining input and output pairs in their original order to match the dynamic training length. For example, the Pareto notebook uses 16 static points and 108 dynamic training samples.

1. Select a static reference. Import an ordered two-column input/output recording, define a theoretical polynomial over the operating range, or let PYDAQ measure a static sweep before dynamic acquisition. An optional third column gives the static gain for AILS. Supply a single operating branch when importing data. Review the imported points in file order and their training or validation assignments. The static range must cover the applied excitation to start a multiobjective identification. With a theoretical polynomial, **Validate with measurements** optionally imports a separate experiment. The results show a comparison in volts, with RMSE and signed bias for measurements inside the theoretical domain. Those points do not enter model fitting or Pareto ranking. For sweeps with a return path, choose the ascending or descending branch. To measure only the curve, configure an automatic sweep and select **Static sweep only**. Inspect the measured branches and choose which one to reuse. **Save selected curve…** exports a two-column file that can be imported in another session.
2. Set **Offline weights** and collect the dynamic data. Select **Build Pareto front** to evaluate the candidates. Different weights can yield the same model, so there may be fewer points than weights. The static validation points are held out before fitting. With **Include static gain** enabled for AILS, dominance uses all three errors and the plot provides two-dimensional projections.
3. Click any point on **01 Pareto front** or row in the right-hand table to automatically select that model and inspect its validation fit in **02 Model fit**. **Best dynamic**, **Best static**, and **Suggested compromise** jump to the corresponding candidates. When an independent test interval is reserved, open **03 Model test** and press **Evaluate on test set** to inspect the reserved test plot and metrics (matching the **02 Model fit** layout). Save the selected model as `.syspy` or export the family report from the **Export…** menu.

If no model passes validation, review the reported reasons. AILS needs a structure with an input term. On a simulated NI-DAQ device the input may vary independently of the output command. Check the recorded response before interpreting a fit. See [identification errors](error_dictionary.md#system-identification-errors).

In **Live identification**, **Live preview weights** defaults to five weights for the two-objective plot. The settings show the current slice, and each update ranks points on that slice's validation data. Use **Stop and keep model** to retain the point shown on screen. To change the weight grid and recompute the front after collection, choose **Stop** and accept the full analysis. Treat scores computed from data already shown during live identification as exploratory.

## Python configuration

The existing `SystemIdentification` options still apply. Use the keyword-only options to select a method, criterion, basis or estimator settings:

```python
from pydaq.system_identification import SystemIdentification

model = SystemIdentification(
    degree=1, information_criterion="bic",
    estimator="RidgeRegression", estimator_options={"alpha": 0.01},
    ext_lsq=False
)
```

For AOLS use `selection_method="aols"` and `ext_lsq=False`. Configure its stopping and selection settings with `aols_terms`, `aols_group_size` and `aols_threshold`. Select the Fourier basis with `basis="fourier"` and set `fourier_harmonics`, `fourier_period` and `fourier_ensemble`.
