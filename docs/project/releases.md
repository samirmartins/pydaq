---
title: Releases and changelog
description: Find published PYDAQ package versions, release metadata, source history and the existing project changelog.
---
# Releases and changelog

The [PyPI package page](https://pypi.org/project/pydaq/) is the official source for published packages and version metadata.

## Recent highlights

### 0.0.9

- **Automatic PRBS design** uses a [step response](../automatic_prbs.md) to choose the register length and samples per bit for System Identification and Data-Driven Control.
- **Six new [excitation signals](../excitation_signals.md)** are available in both experiments. Choose APRBS, multisine, chirp, band-limited noise, ternary PRS or double pulse.
- **[Live identification](../identification_models.md#read-metrics-from-live-and-offline-identification)** lets you follow the model fit during acquisition. Automatic offline selection reserves an independent test interval for the final model.
- **[Model comparison](../identification_models.md#read-and-compare-results)** uses one recording and the same validation samples for both fits. [Advanced settings](../identification_models.md#configure-the-model) include AICc, BIC, AOLS, Fourier basis functions and estimator parameters.
- **[Multiobjective identification](../identification_models.md#multiobjective-identification)** uses MERR and AILS to explore the trade-off between dynamic and static errors. Import a static curve, define it analytically or measure it on the plant.
- **Model export and transfer functions.** Save fitted models as SysIdentPy `.syspy` files. For ARX models, inspect the incremental H(z) and its continuous-time equivalent H(s) obtained by the inverse Tustin transform.
- **Three [offline notebooks](../jupyter_notebooks.md#offline-system-identification-examples)** cover excitation design, ARX models and multiobjective identification without hardware.
- **Desktop startup.** A splash screen appears while the workbench opens. Launching PYDAQ again reuses the open window. SysIdentPy loads only when first needed.
- **Python 3.14** is now supported and tested on Linux and Windows.

### 0.0.8.1

- Arduino firmware detection and clock calibration fixes on Windows.
- NI-DAQ device detection fix in desktop builds.

### 0.0.8

- **Data-Driven Control** with NCbT ([pyncbt](https://pypi.org/project/pyncbt/)) on Arduino, NI-DAQ and simulation, developed by [João Pedro](https://github.com/JoaoLeroy/).
- **New desktop interface:** one window with every experiment, session summaries and help for each guide. Launch with `pydaq` or `pydaq.gui()`.
- **Desktop apps:** Windows `.exe` and Linux `.AppImage` built for each release.
- **New Arduino firmware (PYDAQ4):** board-timed sampling, faster USB link, inputs up to `A15` and pins up to `D53`, and upload from the interface (package ~94% smaller). Upload it again after updating.
- **More accurate experiments:** output changes applied at the exact sample, lost samples reported, and a `timing.json` with every recording.
- **NI-DAQ:** hardware-timed acquisition and generation, outputs back to 0 V after each session, and inputs filtered by terminal configuration.
- **Performance Benchmark** for acquisition and control on Arduino and NI-DAQ.
- **Better results and plots:** identification report with LaTeX export, live PID terms, LQR gain and poles while editing, and reset view, crosshair and PNG export on every plot.
- **Documentation and examples:** new site with real Arduino sessions, error dictionary, and 12 Jupyter notebooks.
- **Python ≥ 3.10**, 80+ bug fixes and more than 1,500 automated tests on Linux and Windows.

### Earlier versions

- **0.0.7 / 0.0.7.1 (June 2026):** LQR control with reference/trajectory tracking, multi-board Arduino firmware upload, and improved hardware error handling.
- **0.0.6 / 0.0.6.1:** Real-time FIR/IIR digital filters, PID control, sampling-rate benchmarking, and unified multi-channel Arduino firmware.
- **0.0.5:** Real-time system identification (`GetModel`) integrated with SysIdentPy.

## Links

- [Full project changelog](https://github.com/samirmartins/pydaq/blob/main/CHANGELOG)
- [GitHub Releases](https://github.com/samirmartins/pydaq/releases)
- [Installation and compatibility](../getting_started/installation.md)
